"""The process that asks macOS for the owner of this Mac: one sentence, one window, one answer (ADR 0199).

`python -I -m heinzel.services.core._owner_check SECONDS SENTENCE` prints `yes`, or the number of macOS's error. Its
answer is worth something only to the process that started it (`_person_here`): anybody else who runs it learns that
somebody touched the reader, and nothing in hz listens. The signed Mac app does the same (`PersonCheck.swift`), and is
asked first where it is installed, for macOS shows the name of the program that asks.

It calls Apple's LocalAuthentication by the C interface every Mac has, for hz's Python brings no bridge to it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import ctypes
import sys
import threading
from typing import Any, Final

OWNER: Final = 2
"""LAPolicyDeviceOwnerAuthentication: a finger, or the login password where there is no reader or it is not known."""
LONGEST: Final = 300.0
"""Seconds a window may stand."""
_GLOBAL_BLOCK: Final = 1 << 28
_REPLY = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool, ctypes.c_void_p)


class _Descriptor(ctypes.Structure):
    _fields_ = (("reserved", ctypes.c_ulong), ("size", ctypes.c_ulong))


class _Block(ctypes.Structure):
    """What a C compiler makes of `^(BOOL success, NSError *error) { … }` when it holds on to nothing."""

    _fields_ = (
        ("isa", ctypes.c_void_p),
        ("flags", ctypes.c_int),
        ("reserved", ctypes.c_int),
        ("invoke", _REPLY),
        ("descriptor", ctypes.POINTER(_Descriptor)),
    )


class OwnerCheck:
    """One question of this process to macOS."""

    def __init__(self) -> None:
        """Load the framework and make its context.

        Raises:
            OSError: If this is no Mac.
        """
        self._objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        ctypes.CDLL("/System/Library/Frameworks/LocalAuthentication.framework/LocalAuthentication")
        for name in ("objc_getClass", "sel_registerName"):
            getattr(self._objc, name).restype = ctypes.c_void_p
            getattr(self._objc, name).argtypes = [ctypes.c_char_p]
        self._context = self._send(self._send(self._class("LAContext"), "alloc"), "init")

    def _class(self, name: str) -> int:
        return int(self._objc.objc_getClass(name.encode()))

    def _send(self, to: int, name: str, *values: Any, takes: tuple[Any, ...] = (), gives: Any = ctypes.c_void_p) -> Any:  # noqa: ANN401 - whatever the method takes and gives
        method = ctypes.CFUNCTYPE(gives, ctypes.c_void_p, ctypes.c_void_p, *takes)(("objc_msgSend", self._objc))
        return method(to, self._objc.sel_registerName(name.encode()), *values)

    def without_a_window(self) -> None:
        """Let macOS refuse where it would need the person: the whole way there and back, and nobody is asked."""
        self._send(self._context, "setInteractionNotAllowed:", 1, takes=(ctypes.c_bool,), gives=None)

    def ask(self, does: str, seconds: float) -> int:
        """Show the window, for so long at most, and answer 0 for a yes or macOS's number for anything else."""
        ends, answered = list[int](), threading.Event()

        def reply(_block: int, yes: bool, error: int | None) -> None:
            ends.append(0 if yes and not error else self._send(error, "code", gives=ctypes.c_long) if error else 1)
            answered.set()

        kind = ctypes.addressof(ctypes.c_void_p.in_dll(ctypes.CDLL(None), "_NSConcreteGlobalBlock"))
        block = _Block(kind, _GLOBAL_BLOCK, 0, _REPLY(reply), ctypes.pointer(_Descriptor(0, ctypes.sizeof(_Block))))
        text = self._send(self._class("NSString"), "stringWithUTF8String:", does.encode(), takes=(ctypes.c_char_p,))
        self._send(
            self._context,
            "evaluatePolicy:localizedReason:reply:",
            OWNER,
            text,
            ctypes.addressof(block),
            takes=(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p),
            gives=None,
        )
        if not answered.wait(seconds):
            self._send(self._context, "invalidate", gives=None)  # takes the window away, and macOS says so at once
            answered.wait()
        return ends[0]


def main(argv: list[str] | None = None) -> int:
    """Ask for so many seconds with this sentence and print the answer; 2 for other arguments, 1 without macOS."""
    arguments = sys.argv[1:] if argv is None else argv
    try:
        seconds, does = arguments
        if not (0 < float(seconds) <= LONGEST and does.strip()):
            return 2
    except ValueError:
        return 2
    try:
        end = OwnerCheck().ask(does, float(seconds))
    except OSError:
        return 1
    print("yes" if end == 0 else end)  # noqa: T201 - its one word to the process that started it
    return 0


if __name__ == "__main__":
    sys.exit(main())
