"""One picture from the request to the file."""

__lazy_modules__ = ["heinzel.modules.shot._page", "heinzel.modules.shot._who"]

import contextlib
import os
from collections.abc import Callable, Collection
from dataclasses import replace
from pathlib import Path

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.shot._find import find_browser
from heinzel.modules.shot._models import Look, Shot, Taken
from heinzel.modules.shot._page import file_name, page_path, pane_id, with_pane
from heinzel.modules.shot._picture import take_picture
from heinzel.modules.shot._who import require_no_service, require_person
from heinzel.spec._picture_sessions import PictureSessions

MOST_NAMES = 1000
"""One name has at most this many pictures in a folder, so a slip in a loop ends."""
NOT_RUNNING = (
    "hz is not running in the background here, or what runs is older than this command. `hz ui status` says which; "
    "`hz ui install` starts it and `hz ui restart` starts it again."
)

type Taker = Callable[[Path, int, str, str, Look], Taken]


def take(  # noqa: PLR0913, PLR0917 - the call's own words and two parts a test replaces
    user: CurrentUser,
    sessions: PictureSessions,
    page: str,
    look: Look,
    out: Path | None,
    plugins: Collection[str] = (),
    panes: Collection[str] = (),
    find: Callable[[], Path] = find_browser,
    taker: Taker = take_picture,
) -> Shot:
    """Check who asks and for what, look with a session that ends with the picture, and write the file.

    `plugins` are the paths of the plugins' pages, `panes` their footer panes as `module:view`.

    Raises:
        HeinzelError: If this caller may not, `page` is none, no browser is here or hz does not run.
    """
    require_person(user)
    require_no_service(None)
    path = page_path(page, plugins)
    if look.pane is not None:
        look = replace(look, pane=(pane := pane_id(look.pane, path, panes)))
        path = with_pane(path, pane)
    file = _file(out or Path(file_name(path, width=look.width, dark=look.dark)))
    program = find()
    session = sessions.open()
    if session is None:
        raise HeinzelError(NOT_RUNNING)
    try:
        require_no_service(session.server)
        taken = taker(program, session.port, session.token, path, look)
    finally:
        sessions.end(session)
    written = _write(file, taken.png)
    notes = [*taken.notes, *([f"{file} was there already."] if written != file else [])]
    return Shot(
        file=written,
        page=path,
        width=look.width,
        height=taken.height,
        scale=taken.scale,
        dark=look.dark,
        notes=notes,
    )


def _file(out: Path) -> Path:
    """Where the picture goes, asked before anything is opened.

    Raises:
        HeinzelError: If it is no PNG file's name or its folder is missing.
    """
    file = Path(os.path.abspath(out.expanduser()))  # noqa: PTH100 - a link stays the name the person gave
    if file.suffix.lower() != ".png":
        msg = f"{file} is no name for a picture: it ends in .png."
        raise HeinzelError(msg)
    if not file.parent.is_dir():
        msg = f"The folder {file.parent} is not there."
        raise HeinzelError(msg)
    return file


def _write(file: Path, png: bytes) -> Path:
    """Write the picture where nothing is yet, readable by its owner only: `file`, else `file-2` and so on.

    The system makes the file and says when one is there, so nothing that appears meanwhile is written over either.

    Raises:
        HeinzelError: If it can't be written.
    """
    names = (file, *(file.with_stem(f"{file.stem}-{number}") for number in range(2, MOST_NAMES)))
    try:
        for name in names:
            with contextlib.suppress(FileExistsError):
                descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                _fill(descriptor, name, png)
                return name
    except OSError as exc:
        msg = f"The picture can't be written to {file} ({exc.strerror})."
        raise HeinzelError(msg) from exc
    msg = f"{file} is there, and {MOST_NAMES - 2} more pictures of that name. Give another name with --out."
    raise HeinzelError(msg)


def _fill(descriptor: int, name: Path, png: bytes) -> None:
    """Write all of the picture into the file just made; when that fails, the file goes again."""
    try:
        rest = memoryview(png)
        while rest:
            rest = rest[os.write(descriptor, rest) :]
    except BaseException:
        name.unlink(missing_ok=True)
        raise
    finally:
        os.close(descriptor)
