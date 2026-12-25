"""Whose process is it? Only one that proves itself a session's is ever ended, all others are none of hz's business.

macOS keeps a process in its sandbox for good and with it every child, whatever group or parent it has later. So each
session's profile allows one random name, the mark, and the system is asked which processes may look it up.
"""

import ctypes
import os
import secrets
import signal
import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from heinzel import HeinzelError

MARK = "dev.heinzel.work."
OWN_PROCESSES = 4  # PROC_UID_ONLY
IDENTITY = 17  # PROC_PIDUNIQIDENTIFIERINFO
IDENTITY_SIZE = 56
VERSION_AT = 32
GLOBAL_NAME = 2 | 0x40000000  # SANDBOX_FILTER_GLOBAL_NAME, and no line in the system's log
ALLOWED, FORBIDDEN = 0, 1


def new_mark() -> str:
    """A name that nobody else can know."""
    return MARK + secrets.token_hex(16)


def may_be_ended(mark: str, asked: Callable[[str], int]) -> bool:
    """Whether one life of a process has proved that it belongs to the session with this mark.

    Args:
        mark: The session's mark.
        asked: Asks the system whether this life of the process may look up a name.

    First a new name of the same kind has to be forbidden, then the mark allowed, and both once more. The system
    forbids everything to a life that is over, so whoever may look up the mark is alive and was alive before; it was
    refused a name, so it is in a sandbox, and it can't leave that or loosen it; and no other sandbox can tell the
    mark from the name beside it. A stranger that enters a sandbox of its own meanwhile may first do everything and
    then less, never first less and then the mark. Any other answer, or none, is no proof.
    """
    beside = new_mark()
    return all(asked(beside) == FORBIDDEN and asked(mark) == ALLOWED for _ in range(2))


class Token(ctypes.Structure):
    """The system's `audit_token_t`: a process by its number and the version of what runs under it."""

    _fields_ = (("val", ctypes.c_uint32 * 8),)


class System:
    """The system's functions for this, or none at all."""

    def __init__(self) -> None:
        """Look them up.

        Raises:
            HeinzelError: If this system lacks one. The proof needs them, so no session starts here.
        """
        try:
            self._check = ctypes.CDLL(None).sandbox_check_by_audit_token
            processes = ctypes.CDLL("/usr/lib/libproc.dylib")
            self._list, self._info = processes.proc_listpids, processes.proc_pidinfo
            self._signal = processes.proc_signal_with_audittoken
        except (AttributeError, OSError) as exc:
            msg = "No work session: this system does not say which processes belong to it."
            raise HeinzelError(msg) from exc
        self._check.argtypes = [Token, ctypes.c_char_p, ctypes.c_int]  # the name follows as a variable argument
        self._info.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
        self._signal.argtypes = [ctypes.POINTER(Token), ctypes.c_int]

    def numbers(self) -> list[int]:
        """The processes of this user, the newest first."""
        size = 4 * (self._list(OWN_PROCESSES, os.getuid(), None, 0) // 4 + 512)
        numbers = (ctypes.c_int * (size // 4))()
        return list(numbers[: self._list(OWN_PROCESSES, os.getuid(), numbers, size) // 4])

    def life(self, pid: int) -> "Life | None":
        """What runs under this number now, if anything does."""
        told = ctypes.create_string_buffer(IDENTITY_SIZE)
        if self._info(pid, IDENTITY, 0, told, IDENTITY_SIZE) != IDENTITY_SIZE:
            return None
        return Life(pid, struct.unpack_from("=I", told, VERSION_AT)[0], self)

    def asked(self, life: "Life", name: str) -> int:
        """Whether it may look up a name; everything is forbidden to a life that is over."""
        return int(self._check(life.token(), b"mach-lookup", GLOBAL_NAME, ctypes.c_char_p(name.encode())))

    def signal(self, life: "Life", number: int) -> None:
        """Signal this life and no other; if it is over, nothing happens."""
        self._signal(ctypes.byref(life.token()), number)


@dataclass(frozen=True, slots=True)
class Life:
    """One life of a process: the system gives its number to another one later, and another version to each."""

    pid: int
    version: int
    _system: System = field(repr=False, compare=False)

    def token(self) -> Token:
        """How the system's functions want it."""
        return Token((ctypes.c_uint32 * 8)(0, 0, 0, 0, 0, self.pid, 0, self.version))

    def belongs(self, mark: str) -> bool:
        """Whether it has proved that it is one of the session with this mark."""
        return may_be_ended(mark, lambda name: self._system.asked(self, name))

    def signal(self, number: signal.Signals) -> None:
        """Signal it, if it is still the same."""
        self._system.signal(self, number)


def members(mark: str) -> Iterator[Life]:
    """The processes of a session, each as soon as it is found, the newest first.

    Yields:
        One life each.

    Raises:
        HeinzelError: If this system can't tell.
    """
    system = System()
    for pid in system.numbers():
        if pid > 1 and pid != os.getpid() and (life := system.life(pid)) and life.belongs(mark):
            yield life
