"""The way back of an update by hand (ADR 0116): a copy of the tool folder from before uv, as the automatic one has.

uv can give up half way ("Directory not empty", a full disk, a kill of its child), and what it leaves may not start
or not be there at all. Then the old version is put back and uv tries again, twice, each time from there. If it doesn't
work, or what it installed isn't what was asked for or doesn't start, the old version goes back for good, the change
is closed, and the services run on. Where uv changed nothing (versions that don't go together, no network) nothing
is copied back and nothing is tried again.
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._announced",
    "heinzel.modules.system.updater._room",
]

import logging
import subprocess
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel.kernel import DaemonHandoverPlan, DaemonMutationScope
from heinzel.kernel._logging import log_event
from heinzel.modules.system.updater._announced import ToolSnapshot
from heinzel.modules.system.updater._room import OtherDiskError
from heinzel.modules.system.updater._update_skip import UpdateSkip

if TYPE_CHECKING:
    from heinzel.modules.system.updater._update_rules import Before

log = logging.getLogger(__name__)
AGAIN = (1.0, 5.0)
"""Seconds before each further try of a uv run that gave up half way."""
WITHOUT_COPY = (
    "This update had no copy to go back to, because hz's state folder (HZ_STATE_DIR) is on another disk than hz."
)
"""The terminal knows it by its first words (`_render.NO_WAY_BACK`)."""
UNCHANGED = "The original installation remains unchanged."
UNCERTAIN = "The installation is uncertain; explicit recovery is required."
type Lifecycle = tuple[DaemonMutationScope | None, DaemonHandoverPlan | None]


@dataclass
class Copy:
    """The tool folder as it was before uv."""

    prefix: Path
    folder: Path
    before: "Before"
    expected: str | None = None
    """The hz this update installs, as far as that is known before."""
    snapshot: ToolSnapshot | None = None
    """None while there is no copy: the old version is in its place, or the new one for good (`retired`)."""
    retired: bool = False
    """The new version is recorded and stays."""

    def take(self) -> None:
        """Copy the tool folder.

        Raises:
            HeinzelError: If it is on another disk than the state folder.
            OSError: If it can't be copied, for example for lack of space.
        """
        content = self.before.content if self.before.matched else None
        self.snapshot = ToolSnapshot.take(self.prefix, self.folder, content=content, expected=self.expected)

    def again(self) -> None:
        """Put the old version back and copy it once more, so that uv starts from what it started from.

        Raises:
            HeinzelError: If the copy can't be put back or taken again.
            OSError: As above.
        """
        if self.snapshot is not None:
            self.snapshot.restore(discard=False)
            self.discard()
        self.take()

    def discard(self) -> None:
        """Delete the copy."""
        snapshot, self.snapshot = self.snapshot, None
        if snapshot is not None:
            snapshot.discard()

    def retire(self) -> None:
        """The new version stays: from here on nothing is put back."""
        self.retired = True
        self.discard()


class UpdateWayBack(UpdateSkip):
    """Puts the tool folder back when an update by hand doesn't get through."""

    _copy: Copy | None = None
    """While an update by hand runs: what it goes back to."""
    _without_copy = False
    """Whether the update by hand in progress had to go on without one."""

    @contextmanager
    def _way_back(
        self, lifecycle: Lifecycle, current: str, expected: str | None = None
    ) -> Generator[Callable[[], None]]:
        """Copy the tool folder, and put it back when the block fails after uv changed something.

        Yields:
            What forgets the copy, once the new version is recorded; it is also forgotten at the end.

        Raises:
            HeinzelError: What the block raised, with what became of hz; or that the copy can't be taken.
            OSError: If the copy can't be taken; nothing was installed.
        """
        scope = lifecycle[0]
        copy = None if self._state is None else self._taken_copy(scope, expected)
        if copy is None:  # no folder to keep one in, or it is on another disk: uv alone, as before there was a copy
            yield lambda: None
            return
        self._copy, before = copy, copy.before
        try:
            yield copy.retire
        except BaseException as exc:
            if copy.retired:
                raise
            if copy.snapshot is not None and self._is_still(before):
                if scope is not None:
                    self._abort_or_leave_pending(scope)
                raise
            try:
                line = self._back(copy, scope, current)
            except HeinzelError as failed:  # why the update failed comes first; the change stays open
                line = str(failed)
            log_event(log, "update.put_back", level=logging.WARNING, error=type(exc).__name__, detail=line)
            if not isinstance(exc, HeinzelError):
                exc.add_note(line)
                raise
            msg = f"{exc}\n{line}"
            raise HeinzelError(msg) from exc
        finally:
            self._copy = None
            copy.discard()

    def _taken_copy(self, scope: DaemonMutationScope | None, expected: str | None) -> Copy | None:
        """The copy an update by hand goes back to; None where none can be put back, which the person then reads.

        Raises:
            HeinzelError: If it can't be taken; nothing was installed, and the change is closed.
            OSError: As above.
        """
        try:
            before = self._fingerprints(include_content=True)
            prefix = self._installation.prefix.resolve(strict=True)
            copy = Copy(prefix, self._state_folder() / "auto-update", before, expected)
            copy.take()
        except OtherDiskError:
            log_event(log, "update.without_copy", level=logging.WARNING, reason="other_disk")
            self._without_copy = True
            return None
        except (HeinzelError, OSError):
            if scope is not None:
                self._abort_or_leave_pending(scope)
            raise
        return copy

    def _with_way_back(self, message: str) -> str:
        """`message` of an update by hand, with one line more when it had no copy to go back to."""
        return f"{message}\n{WITHOUT_COPY}" if self._without_copy else message

    def _back(self, copy: Copy, scope: DaemonMutationScope | None, current: str) -> str:
        """Put the old version back and close the change, so the services go on; what to say of it.

        Raises:
            HeinzelError: If it can't be put back or isn't as it was; the copy stays and is put back at the next start.
        """
        snapshot, copy.snapshot = copy.snapshot, None  # not to be deleted before it is back, whatever happens
        if snapshot is not None:
            self._restore_copy(snapshot, copy.before, current)
        if scope is not None:
            try:
                scope.verified_complete(self._installation.startup_fingerprint())
                scope.finish_without_handover()  # the daemon runs this code already, and its jobs start from it
            except (HeinzelError, OSError) as exc:  # left open: the daemon finishes it (`finish_left`)
                log_event(log, "update.put_back.left_open", level=logging.WARNING, outcome="error", error=str(exc))
        return f"hz {current} and its plugins were put back as they were."

    def _left_as(self, scope: DaemonMutationScope) -> str:
        """What became of hz after uv failed; empty when the copy goes back, for that says it itself."""
        if self._copy is not None and not self._is_still(self._copy.before):
            return ""
        return UNCHANGED if self._abort_or_leave_pending(scope) else UNCERTAIN

    def _attempt(
        self, command: list[str], activity: str, environment: Mapping[str, str]
    ) -> subprocess.CompletedProcess[str]:
        """Run uv; again from the old version, twice, when it gave up after it had begun to change the tool folder.

        Raises:
            HeinzelError: If the last try could not run or finish.
            OSError: If the old version can't be put back or copied again.
        """
        copy = self._copy
        for wait in AGAIN:
            try:
                result = self._installation.attempt(command, activity, environment)
            except HeinzelError:
                if copy is None or self._is_still(copy.before):
                    raise
            else:
                if result.returncode == 0 or copy is None or self._is_still(copy.before):
                    return result
            log_event(log, "update.uv.again", level=logging.WARNING, wait_seconds=wait)
            copy.again()
            SYSTEM_CLOCK.sleep(wait)
        return self._installation.attempt(command, activity, environment)

    def _is_still(self, before: "Before") -> bool:
        """Whether the tool folder is untouched since `before`; doubt counts as changed."""
        try:
            return self._installation.startup_fingerprint() == before.generation
        except (HeinzelError, OSError):
            return False

    def _restore_copy(self, snapshot: ToolSnapshot, before: "Before", current: str) -> str:
        """Put the tool folder back from `snapshot`, so its continuity matches again; the generation it has then.

        Raises:
            HeinzelError: If it can't be put back, or isn't as it was afterwards; explicit recovery is required.
        """
        try:
            snapshot.restore(discard=False)
        except OSError as exc:
            msg = (
                f"The update didn't work and hz {current} couldn't be put back ({exc}). It keeps running until you "
                "restart it; reinstall it before that: uv tool install --reinstall heinzel"
            )
            raise HeinzelError(msg) from exc
        generation = self._installation.startup_fingerprint()
        if generation != before.generation and (
            before.content is None or self._installation.content_fingerprint() != before.content
        ):
            msg = "The installation isn't as it was after putting it back; explicit recovery is required."
            raise HeinzelError(msg)
        # A change that failed half way left the marker; the folder matches its record again. If it can't go, it stays
        # and says so: the next update or `hz ui restart` tries again.
        with suppress(OSError, HeinzelError):
            self._installation.clear_stale_startup_pending()
        if before.matched and not self._installation.startup_state_matches():
            self._installation.record_startup_state(expected=generation)
        snapshot.discard()
        return generation
