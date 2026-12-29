"""Has a file from outside opened by a process of its own, and believes little of what that says (ADR 0214).

The process is `_thing_reader`, behind the sandbox of macOS with everything closed that is not named here: no network,
no folder of the person, nothing it could write to, no other program. It gets the bytes of one file and nothing else.
What comes back is a stranger's word: hz holds it to a size, takes a picture only if it is a plain JPEG, and copies of
that only the parts that draw it.

Elsewhere than on a Mac hz opens no PDF and no picture yet, and says so.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import base64
import binascii
import sys
import threading
from pathlib import Path
from typing import Annotated, Final, Literal, NamedTuple

from pydantic import Field, ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel import _thing_reader
from heinzel.services.core._bounded_process import run_bounded_process
from heinzel.spec._model import BaseModel

type Opens = Literal["pdf", "jpeg", "png", "webp", "gif", "avif"]
"""The kinds that need the reader; the last two only for a picture from the web (ADR 0257)."""

SANDBOX: Final = "/usr/bin/sandbox-exec"
LAUNCHER: Final = """\
import ctypes, os, sys
system = ctypes.CDLL(None)
me = ctypes.c_uint.in_dll(system, "mach_task_self_")
if system.mach_ports_register(me, None, 0) or system.task_set_special_port(me, 4, 0):
    sys.exit(1)
os.execv(sys.argv[1], sys.argv[1:])
"""
"""Lets go of launchd before the reader starts: no rule of a fence stops a program from asking it for things.

It has to be a program before that one. A process looks its line up when it starts and keeps it, whatever it lets go of
later. The same as for a work session (ADR 0192), which another module holds."""
SECONDS: Final = 30.0
AT_ONCE: Final = 2
"""How many files are open at once; the others wait their turn."""
_ANSWER: Final = 16 * 1024 * 1024
_CALLS: Final = (
    "SYS_fsgetpath 217 SYS_searchfs SYS_proc_rlimit_control SYS_shmget SYS_msgget SYS_semget SYS_shmsys SYS_msgsys "
    "SYS_semsys"
)
"""Calls the sandbox lets through without a question: they name a file by its number, or make what outlives a process
(217 is `fsgetpath_ext`). The same as for a work session (ADR 0192), which another module holds."""
RULES: Final = f"""(version 1)
(deny default)
(deny process-info*)
(allow process-info* (target self))
(deny syscall-unix (syscall-number {_CALLS}))
(deny iokit-get-properties)
(deny process-fork)
(allow process-exec* (literal (param "PROGRAM")) (subpath (param "PYTHON")))
(allow sysctl-read (sysctl-name-prefix "hw.") (sysctl-name "kern.hostname" "kern.osrelease" "kern.ostype"
  "kern.version" "kern.osproductversion" "kern.osvariant_status" "sysctl.proc_native"))
(allow file-read* (literal "/") (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom")
  (subpath "/System/Library") (subpath "/System/Cryptexes") (subpath "/System/Volumes/Preboot/Cryptexes")
  (subpath "/usr/lib") (subpath "/usr/share") (subpath (param "PYTHON")) (literal (param "READER"))
  (subpath (param "BESIDE")))
(allow file-read-metadata (path-ancestors (param "PYTHON")) (path-ancestors (param "READER"))
  (path-ancestors (param "PROGRAM")))
"""
"""One constant text: the paths are parameters, so none of them can say something in the sandbox's language."""
KINDS: Final[dict[Opens, str]] = {
    "pdf": "com.adobe.pdf",
    "jpeg": "public.jpeg",
    "png": "public.png",
    "webp": "org.webmproject.webp",
    "gif": "com.compuserve.gif",
    "avif": "public.avif",
}
"""What macOS must call the file too: hz tells a kind by the first bytes, and nothing else gets to be opened."""
_WRONG: Final = {
    "locked": "it is locked with a password",
    "too-large": "it has too many pixels",
    "no-such-page": "it has no such page",
    "other-kind": "it is not what its first bytes say",
}
turn_to_open = threading.BoundedSemaphore(AT_ONCE)


class UnreadableError(HeinzelError):
    """A file hz can't open; its text ends a sentence, such as “it is locked with a password”."""


class Picture(NamedTuple):
    """A picture hz wrote anew."""

    jpeg: bytes
    width: int
    height: int
    pages: int = 1
    """How many pages the file has."""


class _Said(BaseModel):
    problem: str = ""
    pages: int = Field(default=0, ge=0, le=1_000_000)
    text: Annotated[list[str], Field(max_length=_thing_reader.MOST_PAGES)] = []  # noqa: RUF012 - pydantic copies it
    jpeg: str = ""


def can_open() -> bool:
    """Whether this computer opens PDFs and pictures: a Mac with its sandbox."""
    return sys.platform == "darwin" and Path(SANDBOX).is_file()


def pdf_text(raw: bytes) -> tuple[int, list[str]]:
    """How many pages a PDF has, and the text of each; fewer texts than pages when it is too long for hz.

    Raises:
        UnreadableError: If it can't be opened.
    """
    said = _ask(raw, "text", "pdf")
    if sum(map(len, said.text)) > _thing_reader.MOST_TEXT or len(said.text) > said.pages:
        raise UnreadableError(_broken())
    return said.pages, said.text


def pdf_page(raw: bytes, page: int, edge: int) -> Picture:
    """One page of a PDF as a picture whose longer side is `edge` pixels.

    Raises:
        UnreadableError: If it can't be opened, or has no such page.
    """
    return _drawn(_ask(raw, "page", "pdf", edge, page), edge)


def picture(raw: bytes, kind: Opens, edge: int) -> Picture:
    """A picture, written anew: upright, on white, its longer side `edge` pixels at most, and no note from the file.

    Raises:
        UnreadableError: If it can't be opened.
    """
    return _drawn(_ask(raw, "picture", kind, edge), edge)


def _broken() -> str:
    return "it is broken, or made in a way hz doesn't know"


def _drawn(said: _Said, edge: int) -> Picture:
    try:
        jpeg, width, height = plain_jpeg(base64.b64decode(said.jpeg, validate=True))
    except (binascii.Error, ValueError):
        raise UnreadableError(_broken()) from None
    if max(width, height) > edge + 1:
        raise UnreadableError(_broken())
    return Picture(jpeg, width, height, max(said.pages, 1))


def _ask(raw: bytes, what: str, kind: Opens, edge: int = 1, page: int = 0) -> _Said:
    if not can_open():
        msg = "hz can open PDFs and pictures only on a Mac so far; texts and tables it can read here"
        raise UnreadableError(msg)
    with turn_to_open:
        done = run_bounded_process(
            [*command(), what, KINDS[kind], str(edge), str(page)],
            input=base64.b64encode(raw).decode("ascii"),
            cwd=Path("/"),
            env={"LANG": "C.UTF-8", "PYTHONIOENCODING": "utf-8"},
            timeout=SECONDS,
            limit=_ANSWER,
        )
    if done.timed_out:
        msg = "opening it took too long"
        raise UnreadableError(msg)
    if done.returncode != 0 or done.truncated:
        raise UnreadableError(_broken())
    try:
        said = _Said.model_validate_json(done.stdout)
    except ValidationError:
        raise UnreadableError(_broken()) from None
    if said.problem:
        raise UnreadableError(_WRONG.get(said.problem, _broken()))
    return said


def command(script: Path | None = None) -> list[str]:
    """The reader behind its fence, without what it is asked.

    `script`: another program of hz in its place, which sees the reader and the folder it is in itself (ADR 0236).
    """
    program = Path(getattr(sys, "_base_executable", "") or sys.executable).resolve()
    reader = Path(_thing_reader.__file__).resolve()
    begins = script.resolve() if script is not None else reader
    beside = begins.parent if script is not None else reader
    named = {"PROGRAM": program, "PYTHON": Path(sys.base_prefix).resolve(), "READER": reader, "BESIDE": beside}
    given = [part for name, path in named.items() for part in ("-D", f"{name}={path}")]
    inside = [SANDBOX, *given, "-p", RULES, str(program), "-I", "-S", "-B", str(begins)]
    return [str(program), "-I", "-S", "-c", LAUNCHER, *inside]


# A JPEG -------------------------------------------------------------------------------------------------------------

_START, _END, _SCAN, _FRAME = 0xD8, 0xD9, 0xDA, (0xC0, 0xC1, 0xC2)
_DRAWS: Final = frozenset({0xC4, 0xDB, 0xDD, 0xE0, *_FRAME})
"""The parts of a JPEG that draw it: its tables, its size and the plain head. Not the ones that hold notes."""
_RESTARTS: Final = range(0xD0, 0xD8)


def plain_jpeg(data: bytes) -> tuple[bytes, int, int]:
    """`data` without any note in it, and its width and height; only the parts that draw the picture are copied.

    Raises:
        ValueError: If it is no whole, plain JPEG.
    """
    msg = "This is no plain JPEG"
    if data[:2] != bytes((0xFF, _START)):
        raise ValueError(msg)
    kept, at, size = bytearray(data[:2]), 2, (0, 0)
    while True:
        mark = data[at + 1] if data[at : at + 1] == b"\xff" and at + 2 <= len(data) else 0
        if mark == _END and size != (0, 0):
            return bytes(kept + data[at : at + 2]), *size
        length = int.from_bytes(data[at + 2 : at + 4])
        part = data[at : at + 2 + length]
        if mark < min(_DRAWS) or length < 2 or len(part) != length + 2:  # noqa: PLR2004 - it counts itself
            raise ValueError(msg)
        if mark in _FRAME:
            if size != (0, 0) or length < 8:  # noqa: PLR2004 - one frame, with its size
                raise ValueError(msg)
            size = (int.from_bytes(part[7:9]), int.from_bytes(part[5:7]))
            if 0 in size:
                raise ValueError(msg)
        at += len(part)
        if mark == _SCAN:
            end = _end_of_scan(data, at)
            part, at = part + data[at:end], end
        elif mark not in _DRAWS:
            continue
        kept += part


_DRAWN: Final = frozenset({b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"})
"""The parts of a PNG that draw it; the others hold notes, a time, or colours for a printer."""


def plain_png(data: bytes) -> tuple[bytes, int, int]:
    """The same for a PNG.

    Raises:
        ValueError: If it is no whole PNG.
    """
    kept, at, name = bytearray(data[:8]), 8, b""
    while name != b"IEND":
        length = int.from_bytes(data[at : at + 4])
        name, part = data[at + 4 : at + 8], data[at : at + 12 + length]
        if len(part) != length + 12 or data[:8] != b"\x89PNG\r\n\x1a\n":
            msg = "This is no whole PNG"
            raise ValueError(msg)
        if name in _DRAWN:
            kept += part
        at += len(part)
    return bytes(kept), int.from_bytes(kept[16:20]), int.from_bytes(kept[20:24])


def _end_of_scan(data: bytes, at: int) -> int:
    """Where the drawn points end that begin at `at`: at the next mark that is not one of theirs."""
    while (at := data.find(b"\xff", at)) >= 0 and at + 1 < len(data):
        if data[at + 1] != 0 and data[at + 1] not in _RESTARTS:
            return at
        at += 2
    return len(data)
