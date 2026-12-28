"""Take the notices about one Heinzel away when it is deleted for good, also from older archives (ADR 0148).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

from heinzel import Notice
from heinzel.modules.system.notify._store import Store, _write_private  # pyright: ignore[reportPrivateUsage]
from heinzel.services.core._notifications import HeinzelNoticeRemoval

if TYPE_CHECKING:
    from heinzel.modules.system.notify._service import NotifyService


class NoticeRemoval(HeinzelNoticeRemoval):
    """Removes a deleted Heinzel's notices from this user's notification store and its recovery archives."""

    def __init__(self, service: "NotifyService") -> None:
        """Use the store of the notification service."""
        self.store = service.store

    def forget_heinzel(self, session_id: str) -> int:
        """Remove every notice about it; how many."""
        return forget_heinzel(self.store, datetime.now(UTC), session_id)


def _archived_notices(value: object) -> list[object] | None:
    """The notice list of an archived `notices.json`, a legacy list or a state object, or None."""
    if isinstance(value, dict):
        value = cast("dict[str, object]", value).get("notices")
    return cast("list[object]", value) if isinstance(value, list) else None


def _receipt(target: Path) -> dict[str, object]:
    path = target / "receipt.json"
    try:
        loaded: object = json.loads(path.read_bytes()) if path.is_file() else {}
    except ValueError:  # a damaged receipt must not keep the notices: a new one says what went
        loaded = {}
    return cast("dict[str, object]", loaded) if isinstance(loaded, dict) else {}


def _bind_receipt(target: Path, receipt: dict[str, object], text: str, removed: int, at: str) -> None:
    """Point the receipt at the archived `notices.json` as it now is, and close the pending redaction."""
    originals = receipt.get("originals")
    for entry in cast("list[object]", originals) if isinstance(originals, list) else []:
        if isinstance(entry, dict) and cast("dict[str, object]", entry).get("name") == "notices.json":
            cast("dict[str, object]", entry).update(
                sha256=hashlib.sha256(text.encode()).hexdigest(), size=len(text.encode())
            )
    receipt.pop("pending_redaction", None)
    redactions = receipt.setdefault("redactions", list[object]())
    cast("list[object]", redactions).append({"at": at, "file": "notices.json", "notices_removed": removed})
    _write_private(target / "receipt.json", json.dumps(receipt, indent=1) + "\n")


def _redacted_text(value: object, matches: Callable[[object], bool]) -> tuple[str, int] | None:
    """The archived state without the matching notices, and how many went; None when nothing matches."""
    notices = _archived_notices(value)
    if notices is None:
        return None
    kept: list[object] = [item for item in notices if not matches(item)]
    if len(kept) == len(notices):
        return None
    if isinstance(value, dict):
        holder = cast("dict[str, object]", value)
        holder["notices"] = kept
        return json.dumps(holder, indent=1, ensure_ascii=False) + "\n", len(notices) - len(kept)
    return json.dumps(kept, indent=1, ensure_ascii=False) + "\n", len(notices) - len(kept)


def forget_in_archives(store: Store, now: datetime, matches: Callable[[object], bool]) -> int:
    """Remove the notices that `matches` finds from every recovery archive and rebind each receipt (ADR 0148).

    Crash-safe in three writes: the receipt first records a pending redaction with the new file's digest, then the
    archived `notices.json` is replaced, then the receipt is bound to it with a `redactions` line saying when and how
    many, never what. A retry that finds a pending redaction whose digest the file already has only finishes the
    receipt. Returns how many notices were removed.

    Raises:
        OSError: If an archive cannot be rewritten; the deletion that asked retries later.
    """
    root = store.directory.parent / "notify-recovery"
    if not root.is_dir():
        return 0
    removed = 0
    at = now.astimezone(UTC).isoformat()
    with store._locked():  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001 - the store's own writer lock
        for target in sorted(path for path in root.iterdir() if path.is_dir() and not path.is_symlink()):
            archived = target / "notices.json"
            _forget_half_written(archived)
            if not archived.is_file() or archived.is_symlink():
                continue
            try:
                current = archived.read_text(encoding="utf-8")
                found: object = json.loads(current)
            except (ValueError, RecursionError):  # nobody can tell whose notices are in it
                archived.unlink()
                continue
            receipt = _receipt(target)
            pending = receipt.get("pending_redaction")
            if isinstance(pending, dict):
                waiting = cast("dict[str, object]", pending)
                if waiting.get("sha256") == hashlib.sha256(current.encode()).hexdigest():
                    count = waiting.get("notices_removed")
                    _bind_receipt(target, receipt, current, count if isinstance(count, int) else 0, at)
            redacted = _redacted_text(found, matches)
            if redacted is None:
                continue
            text, count = redacted
            receipt = _receipt(target)
            receipt["pending_redaction"] = {
                "sha256": hashlib.sha256(text.encode()).hexdigest(),
                "notices_removed": count,
            }
            _write_private(target / "receipt.json", json.dumps(receipt, indent=1) + "\n")
            _write_private(archived, text)
            _bind_receipt(target, receipt, text, count, at)
            removed += count
    return removed


def _forget_half_written(path: Path) -> None:
    """Remove what a write of this file left that never ended; under the store's lock none goes on."""
    for partial in path.parent.glob(f".{path.name}.*"):
        partial.unlink(missing_ok=True)


def _may_name(raw: bytes, session_id: str) -> bool:
    """False only when all of it can be read and the id is not in it."""
    try:
        return session_id in json.dumps(json.loads(raw))  # read and written anew: an id with escapes is found as well
    except (ValueError, RecursionError):
        return True  # it ends in the middle, or is no text: nobody can tell


def _forget_damaged(store: Store, session_id: str) -> None:
    """A damaged list was set aside whole; a copy goes unless all of it can be read and it does not name the Heinzel."""
    with store._locked():  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001 - the store's own writer lock
        _forget_half_written(store.path)
        for copy in store.path.parent.glob(f"{store.path.name}.damaged-*"):
            if _may_name(copy.read_bytes(), session_id):
                copy.unlink(missing_ok=True)


def forget_heinzel(store: Store, now: datetime, session_id: str) -> int:
    """Remove every notice about one personal Heinzel, kept or archived; how many (ADR 0148).

    Raises:
        OSError: If the store cannot be safely changed; the deletion that asked retries later.
    """

    def about(notice: object) -> bool:
        """Its id is somewhere in it: in an address, of which there are several, a command, a key or who speaks."""
        return session_id in json.dumps(notice)

    def remove(notices: list[Notice]) -> int:
        kept = [notice for notice in notices if not about(notice.model_dump(mode="json"))]
        removed = len(notices) - len(kept)
        notices[:] = kept
        return removed

    removed = store.change(now, remove) if store.path.exists() else 0
    _forget_damaged(store, session_id)  # after the change, which may just have set a damaged list aside
    # A recovery archive is in this state directory too: its copies go, and its receipt is rebound.
    return removed + forget_in_archives(store, now, about)
