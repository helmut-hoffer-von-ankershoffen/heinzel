"""What this workspace is called: at the workspaces it is connected to, and as the folder of its own notes (ADR 0219).

It begins as the name of the computer and is then kept, for a folder must not change its name because somebody renamed
the Mac. It is always one plain name that can be a folder.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import os
import secrets
import unicodedata
from pathlib import Path
from typing import Final

from heinzel import HeinzelError
from heinzel.services.core._computer import computer_name
from heinzel.spec._text import clean_text

FILE: Final = Path("heinzel") / "workspace-name"
LONGEST: Final = 64
_NO_FOLDER: Final = frozenset('/\\:*?"<>|')
_FALLBACK: Final = "this computer"


def as_folder(name: str) -> str:
    """`name` as one folder can be called, in one spelling; empty when nothing of it is left."""
    spelled = unicodedata.normalize("NFC", clean_text(name))
    said = "".join("-" if each in _NO_FOLDER else each for each in spelled)
    return " ".join(said.split())[:LONGEST].strip(" .")


def same_name(name: str) -> str:
    """The same for all names that are one folder on a Mac."""
    if name.isascii():
        return name.lower()  # the same, and a list asks this of every file
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", name).casefold())


def workspace_name(state_dir: Path) -> str:
    """What this workspace is called; the first question decides it.

    Raises:
        HeinzelError: If the name can't be kept.
    """
    path = state_dir.expanduser() / FILE
    try:
        with contextlib.suppress(FileNotFoundError):
            if kept := as_folder(path.read_text(encoding="utf-8")):
                return kept
        name = as_folder(computer_name()) or _FALLBACK
        _keep(path, name)
    except (OSError, UnicodeDecodeError) as exc:
        msg = f"The name of this workspace can't be read or kept: {type(exc).__name__}"
        raise HeinzelError(msg) from exc
    return name


def name_workspace(state_dir: Path, name: str) -> str:
    """Call it something else; whoever asks has made sure that nobody is connected and no folder has the old name.

    Raises:
        HeinzelError: If this can't be the name of a folder, or can't be kept.
    """
    if not (wanted := as_folder(name)):
        msg = "Give this workspace a name with letters in it"
        raise HeinzelError(msg)
    try:
        _keep(state_dir.expanduser() / FILE, wanted)
    except OSError as exc:
        msg = f"The name of this workspace can't be kept: {exc.strerror or type(exc).__name__}"
        raise HeinzelError(msg) from exc
    return wanted


def _keep(path: Path, name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    partial = path.with_name(f".{path.name}.{secrets.token_hex(6)}")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(name + "\n")
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


__all__ = ["as_folder", "name_workspace", "same_name", "workspace_name"]
