"""A made-up tracker plugin for browser tests: every issue and file it takes is written to one folder.

`ACME_TRACKER_DIR` names the folder: `issues.json` holds the issues, `files/` what was attached. An empty file
`refuse-files` in it makes every attach fail, `refuse-issues` every create and `refuse-reads` every read, so a test sees
what the person is told.
"""

import json
import os
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from heinzel import Attachment, HeinzelError, Issue, Module, Window

module = Module("acme-tracker", "A made-up tracker for browser tests.")


def _folder() -> Path:
    return Path(os.environ["ACME_TRACKER_DIR"])


@module.provides("tracker", modes={"read", "write"}, hosts=["acme.invalid"])
class AcmeTracker:
    """Issues as JSON in one folder."""

    def _rows(self) -> list[dict[str, object]]:
        file = _folder() / "issues.json"
        return json.loads(file.read_text(encoding="utf-8")) if file.exists() else []

    def _save(self, rows: list[dict[str, object]]) -> None:
        _folder().mkdir(parents=True, exist_ok=True)
        (_folder() / "issues.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")

    def _change(self, key: str, **changes: object) -> Issue:
        rows = self._rows()
        for row in rows:
            if row["key"] == key:
                row.update({"updated_at": datetime.now(UTC).isoformat(), **changes})
                self._save(rows)
                return self._issue(row)
        msg = f"There is no issue {key}"
        raise HeinzelError(msg)

    def _issue(self, row: Mapping[str, object]) -> Issue:
        return Issue.model_validate({name: row[name] for name in Issue.model_fields if name in row})

    def issues_updated(self, project: str, window: Window) -> list[Issue]:
        """The issues of the project that changed in the window; `refuse-reads` in the folder makes it fail."""
        if (_folder() / "refuse-reads").exists():
            msg = "The tracker is being moved. Try again later."
            raise HeinzelError(msg)
        issues = [self._issue(row) for row in self._rows() if row["project"] == project]
        return [issue for issue in issues if window.since <= issue.updated_at < window.until]

    def create(  # noqa: PLR0913 - the protocol's shape
        self,
        project: str,
        title: str,
        body: str,
        reporter: str,
        labels: list[str],
        *,
        fields: Mapping[str, str] | None = None,
    ) -> Issue:
        """Keep a new issue."""
        if (_folder() / "refuse-issues").exists():
            msg = "The tracker is being moved. Try again later."
            raise HeinzelError(msg)
        rows = self._rows()
        key = f"ACME-{len(rows) + 1}"
        now = datetime.now(UTC).isoformat()
        row: dict[str, object] = {
            "key": key,
            "title": title,
            "url": f"https://acme.invalid/{key}",
            "state": "open",
            "updated_at": now,
            "created_at": now,
            "reporter": reporter,
            "labels": labels,
            "project": project,
            "body": body,
            "fields": dict(fields or {}),
            "notes": [],
        }
        self._save([*rows, row])
        return self._issue(row)

    def claim(self, key: str, actor: str) -> Issue:
        """Assign it."""
        return self._change(key, assignee=actor)

    def transition(self, key: str, state: str, actor: str, note: str | None = None) -> Issue:
        """Move it."""
        del actor, note
        return self._change(key, state=state)

    def note(self, key: str, text: str, actor: str) -> Issue:
        """Keep a comment."""
        del actor
        notes = next((row["notes"] for row in self._rows() if row["key"] == key), [])
        return self._change(key, notes=[*notes, text] if isinstance(notes, list) else [text])

    def attach(self, key: str, name: str, data: bytes, media_type: str, actor: str) -> Attachment:
        """Keep a file next to the issue."""
        del actor
        if (_folder() / "refuse-files").exists():
            msg = "No room for files"
            raise HeinzelError(msg)
        folder = _folder() / "files" / key
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        attachment = Attachment(name=name, media_type=media_type, size=len(data), ref=f"files/{key}/{name}")
        self._change(key, attachments=[attachment.model_dump()])
        return attachment

    def close(self, key: str, actor: str, reason: str) -> Issue:
        """Close it."""
        del actor
        return self._change(key, state="closed", closed_at=datetime.now(UTC).isoformat(), outcome=reason)
