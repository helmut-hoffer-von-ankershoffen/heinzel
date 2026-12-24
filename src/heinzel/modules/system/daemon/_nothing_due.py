"""The word of a job that nothing is due for it for a while, and whether it still holds (ADR 0169).

A child tells it to the supervisor through a pipe as it ends. The supervisor runs none of the job's code and believes
nothing it can't check: a time at most an hour ahead, and at most eight of hz's own files, never through a link. A file
that changed while the job ran, or anything odd, and the job runs at its next slot as if it had said nothing. The word
is kept in memory only, so another supervisor, such as the one of an update, asks every job again.
"""

import contextlib
import json
import logging
import os
import stat
from collections.abc import Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast

from heinzel.kernel._logging import log_event

if TYPE_CHECKING:
    from heinzel import NothingDue

logger = logging.getLogger(__name__)

VARIABLE = "HEINZEL_JOB_WORD"
"""The environment variable of a child that names the descriptor its word goes to."""
LONGEST = timedelta(hours=1)
"""A job is asked again after this at the latest: what it forgot to name, it finds out then."""
EARLY = timedelta(minutes=1)
"""A slot this shortly before the time a job named runs: a start takes seconds, and the next slot would be too late."""
MOST_FILES = 8
MOST_BYTES = 8192
_JUST_NOW = timedelta(seconds=2)
"""How coarse a file system's times may be: a file changed this shortly before the start may have been read before."""

type Mark = tuple[int, int, int, int, int] | None
"""What changes with a file: its kind, number, size and times; None while it doesn't exist."""


class OddError(ValueError):
    """What a job said, or a file it named, is not what may be believed; the text names no path."""


@dataclass(frozen=True, slots=True)
class Rest:
    """Until when nothing is due for a job, and what must stay as it is for that."""

    since: datetime
    until: datetime
    files: Mapping[Path, Mark]
    common: object
    """The state of the settings files and of the installation when the run began."""
    roots: Sequence[Path]

    def holds(self, now: datetime, common: object) -> bool:
        """Whether a slot at `now` needs no run."""
        if not self.since <= now < self.until - EARLY or common != self.common:
            return False
        try:
            return all(mark(path, self.roots) == before for path, before in self.files.items())
        except (OSError, OddError):
            return False


def mark(path: Path, roots: Sequence[Path]) -> Mark:
    """The state of `path`, a file or folder below one of `roots` without a link on the way there.

    Raises:
        OddError: If it is elsewhere, behind a link, or neither a file nor a folder.
        OSError: If it can't be looked at.
    """
    found = _look(path, roots)
    return None if found is None else (found.st_mode, found.st_ino, found.st_size, found.st_mtime_ns, found.st_ctime_ns)


def _look(path: Path, roots: Sequence[Path]) -> os.stat_result | None:
    root = next((root for root in roots if path != root and path.is_relative_to(root)), None)
    if root is None or os.path.normpath(path) != str(path):
        msg = "a file outside hz's own folders"
        raise OddError(msg)
    found: os.stat_result | None = None
    place = root
    for part in path.relative_to(root).parts:
        place /= part
        try:
            found = os.lstat(place)
        except FileNotFoundError:
            return None
        if not (stat.S_ISDIR(found.st_mode) or stat.S_ISREG(found.st_mode)):
            msg = "a link, or something that is no file"
            raise OddError(msg)
    return found


def _changed_since(path: Path, roots: Sequence[Path], began: datetime) -> bool:
    """Whether `path` may have changed since `began`; for one that isn't there, the folder it would be in.

    The time a file was put in its place counts, not only the one it was written: a rename keeps the second.
    """
    found = _look(path, roots)
    place = path
    while found is None and place.parent not in roots:
        place = place.parent
        found = _look(place, roots)
    if found is None:
        found = place.parent.stat()
    return max(found.st_mtime, found.st_ctime) >= (began - _JUST_NOW).timestamp()


def rest_from(word: bytes, job: str, ran: tuple[datetime, datetime], common: object, roots: Sequence[Path]) -> Rest:
    """What the supervisor makes of `word`, said by a run of `job` that `ran` from the first time to the second.

    Raises:
        OddError: If any of it is not what may be believed.
        OSError: If a file it names can't be looked at.
    """
    began, now = ran
    if len(word) > MOST_BYTES:
        msg = "too long"
        raise OddError(msg)
    try:
        data: object = json.loads(word)
    except (ValueError, RecursionError):
        msg = "not JSON"
        raise OddError(msg) from None
    table = cast("dict[str, object]", data) if isinstance(data, dict) else {}
    if table.get("job") != job:
        msg = "about another job"
        raise OddError(msg)
    until, names = _moment(table.get("until")), table.get("unless")
    if not now < until <= now + LONGEST:
        msg = "a time that is over, or more than an hour ahead"
        raise OddError(msg)
    if not isinstance(names, list) or len(cast("list[object]", names)) > MOST_FILES:
        msg = "no short list of files"
        raise OddError(msg)
    files: dict[Path, Mark] = {}
    for name in cast("list[object]", names):
        if not isinstance(name, str) or "\0" in name:
            msg = "no path"
            raise OddError(msg)
        path = Path(name)
        files[path] = mark(path, roots)
        if _changed_since(path, roots, began):
            msg = "a file that changed while the job ran"
            raise OddError(msg)
    return Rest(since=now, until=until, files=files, common=common, roots=tuple(roots))


def _moment(value: object) -> datetime:
    """A time with its zone.

    Raises:
        OddError: If `value` is none.
    """
    with contextlib.suppress(ValueError):
        if isinstance(value, str) and (parsed := datetime.fromisoformat(value)).tzinfo is not None:
            return parsed
    msg = "no time"
    raise OddError(msg)


# The child's side ----------------------------------------------------------------------------------------------------


def told_to(environment: MutableMapping[str, str] = os.environ) -> int | None:
    """The descriptor the supervisor listens at, taken out of the environment; None if nobody does."""
    value = environment.pop(VARIABLE, "")
    if not value.isdecimal():
        return None
    try:
        return int(value) if stat.S_ISFIFO(os.fstat(int(value)).st_mode) else None
    except (OSError, OverflowError):
        return None


def tell(descriptor: int, job: str, answer: "NothingDue", now: datetime) -> None:
    """Tell the supervisor what `job` answered; it checks it, and without a word the job runs at its next slot."""
    longest = now + LONGEST
    try:  # the job did its work: an answer of the wrong kind must not make a failure of it
        until = longest if answer.until is None else min(answer.until, longest)
        said = {"job": job, "until": until.isoformat(), "unless": [str(path) for path in answer.unless]}
    except TypeError:
        reason = "no time with a zone, or no list of files"
        log_event(logger, "daemon.job.word_ignored", level=logging.WARNING, job=job, reason=reason)
        return
    os.set_blocking(descriptor, False)
    with contextlib.suppress(OSError):  # nobody listens any more
        os.write(descriptor, json.dumps(said).encode()[: MOST_BYTES + 1])
