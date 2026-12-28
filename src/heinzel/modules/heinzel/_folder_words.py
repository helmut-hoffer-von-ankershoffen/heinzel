"""The files of a folder as a Heinzel hears of them: the newest by name, or where words stand in them (ADR 0246).

`_folder_search` says which files have the words. Here each of those is opened again, part by part, and only then its
words are told, and with them whose they are. A name is its writer's words too.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._folder_search",
    "heinzel.modules.heinzel._thing_journal",
    "heinzel.modules.heinzel._thing_mark",
]

import time
import unicodedata
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel import _thing_text as reading
from heinzel.modules.heinzel._folder_search import looked_up, ripgrep, with_words
from heinzel.modules.heinzel._thing_folder import File, GivenFolder
from heinzel.modules.heinzel._thing_journal import open_file
from heinzel.modules.heinzel._thing_mark import mark_of_names, read_marked

if TYPE_CHECKING:
    from heinzel.modules.heinzel._space_record import SpaceRecord

NAMED: Final = 60
"""The most files of a folder that are named at once."""
SEARCHED: Final = 400
"""The most PDFs of a folder that one search opens, the newest first, and how long it may take."""
_SECONDS: Final = 20.0
_NO_WORDS: Final = frozenset(
    {
        *("jpg", "jpeg", "png", "gif", "heic", "webp", "tiff", "mov", "mp4", "m4a", "mp3", "wav", "zip"),
        *("docx", "xlsx", "pptx", "doc", "xls", "ppt", "pages", "numbers", "key", "odt", "ods"),
    }
)
"""The endings of files that have no words hz can search."""


def newest(
    folder: GivenFolder,
    files: Sequence[tuple[str, int, float]],
    record: "Callable[[], SpaceRecord | None]",
    sees: Callable[[int], None],
    most: int = NAMED,
) -> list[str]:
    """The newest files as they are told; a name is its writer's words too, so the turn takes the highest mark."""
    first = sorted(files, key=lambda each: each[2], reverse=True)[:most]
    if mark := mark_of_names(folder, [each[0] for each in first], record):
        sees(mark)
    return [f"{path} ({_size(size)}, {datetime.fromtimestamp(changed, UTC):%Y-%m-%d})" for path, size, changed in first]


def _size(size: int) -> str:
    return f"{size / 1024**2:.1f} MB" if size >= 1024**2 else f"{max(1, size // 1024)} KB"


def in_folder(
    folder: GivenFolder,
    words: Sequence[str],
    below: str,
    record: "Callable[[], SpaceRecord | None]" = lambda: None,
    sees: Callable[[int], None] = lambda _whose: None,
) -> str:
    """The files of a folder, or where words stand in them and in their names.

    `record`, `sees`: what hz knows of the folder, and who is told of a stranger's words in what was found.
    """
    if not words:
        listed = [each for each in folder.files() if not below or each[0].startswith(f"{below}/")]
        lines = newest(folder, listed, record, sees)
        more = f" Here are the newest {len(lines)}." if len(lines) < len(listed) else ""
        return "\n".join([f"{len(listed):,} file{'' if len(listed) == 1 else 's'}.{more}", *lines])
    files = [each for each in folder.every() if not below or each.path.startswith(f"{below}/")]
    files.sort(key=lambda each: each.changed, reverse=True)
    low = [unicodedata.normalize("NFC", each).casefold() for each in words]
    named = [each for each in files if any(word in unicodedata.normalize("NFC", each.path).casefold() for word in low)]
    told = newest(folder, [each[:3] for each in named], record, sees, 20)
    names = [f"In the names: {len(named)}", *told]
    return "\n".join(
        _in_all(folder, files, words, below, names, lambda path: _where(folder, path, words, record, sees))
    )


def _in_all(  # noqa: PLR0913, PLR0917 - what is asked, where, and what is known of it already
    folder: GivenFolder,
    files: Sequence[File],
    words: Sequence[str],
    below: str,
    names: Sequence[str],
    where: Callable[[str], list[str] | None],
) -> list[str]:
    """What stands in the files that have the words, the newest first, as many as there is room for.

    A PDF keeps its words packed, so each is opened, up to a limit; every other file is known to have them.
    """
    until, room, said = time.monotonic() + _SECONDS, reading.ROOM, list[str]()
    texts = [each for each in files if each.here and _ending(each.path) not in {"pdf", *_NO_WORDS}]
    away = sum(not each.here for each in files)
    program = ripgrep() if texts and not away else None
    having, left = with_words(program, folder.place, below, words) if program is not None else None, 0
    if having is None:
        having, left = looked_up(folder, texts, words, until)
    pdfs = [each for each in files if each.here and _ending(each.path) == "pdf"]
    have = having & {each.path for each in texts}
    looked_at, shown, late = {each.path for each in pdfs[:SEARCHED]}, 0, 0
    for each in files:
        text = each.path in have
        if not text and each.path not in looked_at:
            continue
        if room < 0 or time.monotonic() > until:
            late += not text
            continue
        if found := where(each.path):
            said += [f"{each.path}:", *found]
            room -= sum(map(len, found))
            shown += text
    head = f"Looked into {f'{len(files) - left:,} of' if left else 'all'} {len(files):,} files."
    head += f" {len(have):,} with these words{', PDFs not counted' if pdfs else ''}."
    if shown < len(have):
        head += f" Here are the newest {shown}; ask with more exact words or `below` for the others."
    if not have and not said and len(names) == 1:
        head += (
            " Only these words were looked for, not what they mean. Unless you did, look again now with the same words "
            "in English and in your person's language; only then say that there is nothing."
        )
    return [head + _not_opened(files, late + len(pdfs) - len(looked_at), away), *names, *said]


def _not_opened(files: Sequence[File], late: int, away: int) -> str:
    """Which files were not looked into, and why."""
    dark, said = sum(_ending(each.path) in _NO_WORDS for each in files), ""
    if late:
        said += f" {late:,} older PDFs were not opened."
    if away:
        said += f" {away:,} are only in iCloud and were not opened; file_read fetches one."
    if dark:
        said += f" {dark:,} have no words hz can search, such as photos and Office files."
    return said


def _where(
    folder: GivenFolder,
    path: str,
    words: Sequence[str],
    record: "Callable[[], SpaceRecord | None]",
    sees: Callable[[int], None],
) -> list[str] | None:
    """Where the words stand in one file; None when it has no words hz can read."""
    try:
        raw, _, mark = read_marked(folder, path, record, noted=False)
        opened = open_file(raw, path.rsplit("/", 1)[-1], words_only=True)
    except HeinzelError:
        return None
    found = [line for line in reading.places(opened.pages(), words) if not line.endswith(": nowhere")]
    if found:
        known = record()
        sees(max(mark, known.mark_of(path) if known is not None else 0))
    return found


def _ending(path: str) -> str:
    return path.rpartition(".")[2].casefold()


__all__ = ["in_folder", "newest"]
