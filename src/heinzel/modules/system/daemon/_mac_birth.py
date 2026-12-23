"""The number macOS gives every process: it counts up within a boot and is never given away again.

In a file of its own, so that an hz that runs on while an update replaces its files finds it: `_left_at_work` asks for
it, and `_process_birth`, which had it before, may be in memory in an older form.
"""

import ctypes

_MAC_UNIQUE_INFO = 17
_MAX_UNIQUE_ID = (1 << 63) - 1


class _MacUniqueInfo(ctypes.Structure):
    _fields_ = [
        ("uuid", ctypes.c_ubyte * 16),
        ("unique_id", ctypes.c_uint64),
        ("parent_unique_id", ctypes.c_uint64),
        ("id_version", ctypes.c_int32),
        ("reserved2", ctypes.c_uint32),
        ("reserved3", ctypes.c_uint64),
        ("reserved4", ctypes.c_uint64),
    ]


def mac_unique(pid: int) -> tuple[int, int] | None:
    """When the process `pid` was born and the one that started it; None when there is none or libproc doesn't say."""
    try:
        library = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        query = library.proc_pidinfo
        query.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
        query.restype = ctypes.c_int
        info = _MacUniqueInfo()
        size = ctypes.sizeof(info)
        result: int = query(pid, _MAC_UNIQUE_INFO, 0, ctypes.byref(info), size)
        unique, parent = int(info.unique_id), int(info.parent_unique_id)
        if result != size or not 0 < unique <= _MAX_UNIQUE_ID or parent < 0:
            return None
    except (OSError, ValueError, AttributeError):
        return None
    else:
        return unique, parent
