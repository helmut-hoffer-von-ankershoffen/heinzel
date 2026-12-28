"""Reads the scheduled tasks Claude Desktop keeps on this Mac, and the last words of their runs (ADR 0250).

Claude keeps a list `scheduled-tasks.json` for its Code tab and one for Cowork, by account; each row names a `SKILL.md`
with the prompt. A session that a task began names the task, and the file of the talk has its answer. hz reads all of
this and writes none of it: there is no code here that opens a file of Claude for writing.

What stands in there is data. A link is not followed, a large file is not read, and an odd row is said to be odd.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._skill_text"]

import contextlib
import hashlib
import json
import os
import re
import stat
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, NamedTuple, cast

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._skill_text import taken_apart
from heinzel.modules.heinzel._takeover_models import MAX_PROMPT, ClaudeTask, RunResult, Source, ToolUsed

_PLACES: Final[tuple[tuple[str, Source], ...]] = (
    ("claude-code-sessions", "code"),
    ("local-agent-mode-sessions", "cowork"),
)
_LIST: Final = "scheduled-tasks.json"
_LARGEST_LIST: Final = 4_000_000
_TAIL: Final = 2_000_000
"""So much of the end of a talk is read to find its last answer."""
_SESSION: Final = 2_000_000
_TEXT: Final = 20_000
_ID: Final = re.compile(r"^[A-Za-z0-9_-]{1,120}$")
_MOST_SESSIONS: Final = 2000
_CHANGES: Final = frozenset({"acceptEdits", "bypassPermissions"})

type Row = dict[str, Any]


def claude_folder() -> Path:
    """Where Claude Desktop keeps its files on a Mac."""
    return Path.home() / "Library" / "Application Support" / "Claude"


def _read(path: Path, most: int, *, tail: bool = False) -> bytes:
    """A regular file of this user, no link; with `tail` only its end.

    Raises:
        OSError: If it is none, too large, or can't be read.
    """
    handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    with os.fdopen(handle, "rb") as file:
        info = os.fstat(handle)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            msg = "no file of yours"
            raise OSError(msg)
        if info.st_size > most:
            if not tail:
                msg = "too large"
                raise OSError(msg)
            file.seek(info.st_size - most)
        return file.read(most)


def _json(path: Path, most: int) -> Row | None:
    """The object in a file; None when there is none."""
    try:
        found = json.loads(_read(path, most))
    except (OSError, ValueError, RecursionError):
        return None
    return cast("Row", found) if isinstance(found, dict) else None


def _moment(value: object) -> datetime | None:
    """A moment as Claude writes it: milliseconds since 1970, or ISO 8601."""
    with contextlib.suppress(ValueError, OverflowError, OSError):
        if isinstance(value, int | float) and not isinstance(value, bool):
            return datetime.fromtimestamp(value / 1000, UTC)
        if isinstance(value, str) and value:
            read = datetime.fromisoformat(value)
            return read.astimezone(UTC)
    return None


def _text(value: object, most: int) -> str:
    return (
        "".join(each if each.isprintable() else " " for each in value)[:most].strip() if isinstance(value, str) else ""
    )


def _texts(value: object) -> list[str]:
    return [each for each in cast("list[object]", value) if isinstance(each, str)] if isinstance(value, list) else []


def key_of(*parts: str) -> str:
    """The id of a task here; an account's own id does not show in it."""
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


class Found(NamedTuple):
    """What stands in Claude's lists."""

    tasks: list[ClaudeTask]
    problems: list[str]
    whole: bool
    """Whether there was a list and each could be read: only then a task that is not in it is gone."""


class ClaudeTasks:
    """What stands in Claude's files now, read afresh each time."""

    def __init__(self, folder: Path | None = None) -> None:
        """`folder`: Claude Desktop's own; None: where it is on a Mac."""
        self._folder = folder or claude_folder()

    def _lists(self) -> Iterator[tuple[Path, Source]]:
        for name, source in _PLACES:
            with contextlib.suppress(OSError):
                for path in sorted((self._folder / name).glob(f"*/*/{_LIST}")):
                    yield path, source

    def all(self) -> Found:
        """Every task, and what could not be read."""
        found, problems, lists = list[ClaudeTask](), list[str](), 0
        for path, source in self._lists():
            lists += 1
            where = "the Code tab" if source == "code" else "Cowork"
            kept = _json(path, _LARGEST_LIST)
            rows = kept.get("scheduledTasks") if kept is not None else None
            if not isinstance(rows, list):
                problems.append(f"The list of scheduled tasks of {where} in Claude Desktop can't be read.")
                continue
            for row in cast("list[object]", rows):
                try:
                    found.append(self._task(path.parent, source, cast("Row", row)))
                except (ValidationError, KeyError, TypeError, AttributeError):
                    problems.append(
                        f"One scheduled task of {where} in Claude Desktop is written in a way hz can't read."
                    )
        return Found(found, list(dict.fromkeys(problems)), whole=lists > 0 and not problems)

    def _task(self, account: Path, source: Source, row: Row) -> ClaudeTask:
        name, cron, once = str(row["id"]), row.get("cronExpression"), _moment(row.get("fireAt"))
        prompt, about, problem = _prompt(row.get("filePath"), name)
        moved = row.get("migratedToRemote")
        there = isinstance(moved, dict) and "triggerId" in moved and "revertedAt" not in moved
        folders = [*_texts(row.get("userSelectedFolders")), *([row["cwd"]] if isinstance(row.get("cwd"), str) else [])]
        return ClaudeTask(
            key=key_of(source, account.parent.name, account.name, name),
            source=source,
            title=_text(row.get("displayName"), 80) or _text(name.replace("-", " ").replace("_", " "), 80).capitalize(),
            about=about,
            prompt=prompt,
            cron=_text(cron, 200),
            once=once,
            on=row.get("enabled") is True or there,  # hz can't see whether it is off in the cloud
            in_cloud=there,
            folders=list(dict.fromkeys(folders)),
            tools=[*_tools(row.get("approvedPermissions"))],
            changes=row.get("permissionMode") in _CHANGES,
            last_run=_moment(row.get("lastRunAt")),
            problem=problem,
        )

    # What came of its runs --------------------------------------------------------------------------------------------

    def runs(self, key: str, most: int = 5) -> list[RunResult]:
        """The last runs of a task, the newest first, each with its last answer where hz finds it."""
        for path, source in self._lists():
            rows = (_json(path, _LARGEST_LIST) or {}).get("scheduledTasks")
            for row in cast("list[object]", rows) if isinstance(rows, list) else []:
                name = str(cast("Row", row).get("id")) if isinstance(row, dict) else ""
                if name and key_of(source, path.parent.parent.name, path.parent.name, name) == key:
                    return [_result(*each) for each in _sessions(path.parent, name)[:most]]
        return []


def _prompt(path: object, name: str) -> tuple[str, str, str]:
    """The prompt, its short description, and why it can't be read. Only the task's own `SKILL.md` is opened."""
    missing = "hz can't read the prompt of this task."
    if not isinstance(path, str) or not _ID.match(name):
        return "", "", missing
    place = Path(path)
    if place.name != "SKILL.md" or place.parent.name != name or not place.is_absolute() or ".." in place.parts:
        return "", "", missing
    try:
        text = _read(place, MAX_PROMPT * 4).decode()
    except (OSError, UnicodeDecodeError):
        return "", "", missing
    try:
        apart = taken_apart(text)
        body, about = apart.body, apart.description
    except HeinzelError:
        body, about = text, ""
    return body.strip()[:MAX_PROMPT], _text(about, 300), "" if len(body) <= MAX_PROMPT else "The prompt is cut here."


def _tools(allowed: object) -> Iterator[ToolUsed]:
    for each in cast("list[object]", allowed)[:200] if isinstance(allowed, list) else []:
        said = cast("Row", each) if isinstance(each, dict) else {}
        if name := _text(said.get("toolName"), 256):
            yield ToolUsed(name=name, rule=_text(said.get("ruleContent"), 1000))


def _sessions(account: Path, task: str) -> list[tuple[Path, Row, datetime]]:
    """The sessions that this task began, the newest first."""
    found = list[tuple[Path, Row, datetime]]()
    for path in sorted(account.glob("local_*.json"), key=_changed, reverse=True)[:_MOST_SESSIONS]:
        said = _json(path, _SESSION)
        if said is not None and said.get("scheduledTaskId") == task and (at := _moment(said.get("createdAt"))):
            found.append((path, said, at))
    return sorted(found, key=lambda each: each[2], reverse=True)


def _changed(path: Path) -> float:
    try:
        return path.lstat().st_mtime
    except OSError:
        return 0.0


def _result(path: Path, said: Row, at: datetime) -> RunResult:
    last, talk = _moment(said.get("lastActivityAt")), str(said.get("cliSessionId") or "")
    seconds = (last - at).total_seconds() if last is not None and last > at else None
    files = [path.with_suffix("") / "audit.jsonl"]
    if _ID.match(talk):
        config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        for top in (path.with_suffix("") / ".claude", config):
            with contextlib.suppress(OSError):
                files += (top / "projects").glob(f"*/{talk}.jsonl")
    text = next((found for each in files if (found := last_answer(each))), "")
    return RunResult(
        at=at, text=text, went="" if text else "hz can't find what it said; look in Claude.", seconds=seconds
    )


def last_answer(path: Path) -> str:
    """The last text an answer has in the file of a talk; empty when there is none."""
    try:
        lines = _read(path, _TAIL, tail=True).decode(errors="replace").splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        if '"assistant"' not in line:
            continue
        with contextlib.suppress(ValueError, AttributeError, TypeError, RecursionError):
            said = json.loads(line)
            if said.get("type") != "assistant" or said.get("isSidechain") is True:
                continue
            message = said.get("message")
            parts = cast("list[object]", cast("Row", message)["content"]) if isinstance(message, dict) else []
            rows = [cast("Row", each) for each in parts if isinstance(each, dict)]
            text = "\n".join(each["text"] for each in rows if each.get("type") == "text")
            if text.strip():
                return text.strip()[:_TEXT]
    return ""


__all__ = ["ClaudeTasks", "claude_folder", "key_of", "last_answer"]
