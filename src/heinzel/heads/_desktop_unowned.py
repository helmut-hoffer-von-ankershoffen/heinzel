"""An app here that hz has no record of: one from a download, of an older hz, or replaced by its own updater.

`hz app install` takes over a genuine one: it is replaced where it is, like hz's own app, and kept like that one until
the new app was seen to run (`_desktop_previous`). Whatever else is in the way goes to the Trash at once, where the
person can take it back. Both wait until the new app is here, checked, and known to run on this Mac.
"""

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from heinzel import HeinzelError
from heinzel.heads import _desktop_messages as say
from heinzel.heads._desktop_receipt import Receipt
from heinzel.heads._desktop_release import VERSION
from heinzel.heads._desktop_sync import sync_directory
from heinzel.kernel import private_write
from heinzel.kernel._desktop_app import read_bundle
from heinzel.kernel._desktop_update_failure import may_replace_app


def to_trash(app: Path, home: Path) -> Path:
    """Move `app` to the Trash under Heinzel's name and the time.

    Raises:
        OSError: If macOS refuses it; the app stays where it is.
    """
    trash = home / ".Trash" / f"Heinzelmaennchen {time.strftime('%Y-%m-%d %H.%M.%S')}.app"
    while os.path.lexists(trash):  # another one of the same second
        trash = trash.with_stem(f"{trash.stem} 2")
    app.rename(trash)
    sync_directory(app.parent)
    return trash


@dataclass
class Unowned:
    """What one install replaces of such apps; `notes` hears what became of them, in plain words."""

    home: Path
    config: Path
    notes: list[str]
    taken: tuple[Path, Receipt] | None = None
    """The app hz takes over, and the record it gets."""
    leaving: list[Path] = field(default_factory=list[Path])
    """What goes to the Trash."""

    def look(self, executable: Path, in_use: Callable[[Path], bool], *, replace: bool) -> None:
        """Find what an install by `executable` replaces; nothing is moved yet.

        Without `replace`, only genuine apps, and only when none here is hz's own. The first genuine one is taken over.

        Raises:
            DesktopInstallationError: If one is not genuine and may not go, is running, or is another account's.
        """
        from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

        present = [app for app in installer.bundles(self.home) if os.path.lexists(app)]
        unowned = [app for app in present if not self._owned(app)]
        if not replace and unowned != present:
            return
        for app in unowned:
            reason, found = installer.not_genuine(app), read_bundle(app)
            everyone = app.parent == installer.SYSTEM_APPLICATIONS
            if reason is not None and not replace:
                detail = f"{app} is not a Heinzel app hz may replace: {reason}."
                refused = installer.conflict(detail, say.not_genuine(app, reason, everyone=everyone))
                raise refused
            version = "" if reason is not None or found is None else found.version or ""
            if found is not None and VERSION.fullmatch(version) and unowned == present and self.taken is None:
                if not may_replace_app(app):
                    msg = f"This account may not replace {app}."
                    raise installer.DesktopInstallationError(msg, say.other_account(app))
                self.taken = app, Receipt.create(app, version, executable, native=found.variant == "native")
            elif in_use(app):
                msg = f"{app} is in use."
                raise installer.DesktopInstallationError(msg, say.app_running(app.parent))
            else:
                self.leaving.append(app)

    def _owned(self, app: Path) -> bool:
        from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

        try:
            return installer.owned_installation(app, self.config) is not None
        except HeinzelError:
            return False

    def clear(self) -> None:
        """Move what leaves to the Trash, and write the record of the app hz takes over; a second call does nothing.

        Raises:
            DesktopInstallationError: If one cannot be moved.
        """
        from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

        for app in self.leaving:
            try:
                self.notes.append(say.trashed_copy(app, to_trash(app, self.home).name))
            except OSError as exc:
                msg = say.MSG_TRASH_FAILED.format(bundle=app, reason=exc.strerror)
                problem = say.trash_failed(app, everyone=app.parent == installer.SYSTEM_APPLICATIONS)
                raise installer.DesktopInstallationError(msg, problem) from exc
        if self.leaving:  # a record that named one of them would stand in the way of the new one
            self.notes += installer.clear_orphaned_record(self.home, self.config, forget=True)
        if self.taken is not None:
            app, record = self.taken
            private_write(self.config / installer.INSTALLATION_BINDING, record.binding().decode())
            private_write(self.config / installer.INSTALLATION_RECEIPT, record.metadata().decode())
            self.notes.append(say.taken_over(app))
        self.taken, self.leaving = None, []
