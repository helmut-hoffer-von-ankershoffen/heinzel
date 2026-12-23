"""The flags for a Python of the installed tool that hz starts isolated: nobody else's modules, no compiled code in it.

A file of its own: a published hz that has replaced its files loads this one new, whatever it has in memory
(`tests/unit/cross_version_imports_test.py`).
"""

import sys


def isolated() -> list[str]:
    """`-I`, and what it would drop: `-B`, or the cache folder for compiled code (`_bytecode.keep_bytecode_in_cache`).

    Isolated, Python ignores `PYTHONPYCACHEPREFIX`. A child of the daemon or of the web server then compiled into the
    tool all the same, in the way of the uv that replaces it.
    """
    if sys.dont_write_bytecode:
        return ["-I", "-B"]
    return ["-I", *(["-X", f"pycache_prefix={sys.pycache_prefix}"] if sys.pycache_prefix else [])]
