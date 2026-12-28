"""Begins the process that makes files: `python -I -S -B start.py`, behind the fence of `_thing_fence` (ADR 0236).

What to do comes in on standard input as JSON, files in it as base64; what was made goes out as one line of JSON. The
process sees no folder of the person and no network. hz's packages are not there either, so this names them itself.
"""

import importlib.util
import json
import resource
import sys
import threading
from pathlib import Path
from types import ModuleType

SECONDS = 40
"""Of the processor, for one call."""


def _named() -> None:
    """Make `heinzel.modules.heinzel` a name that holds this folder and the reader, and nothing else.

    Raises:
        SystemExit: If one of them is not there.
    """
    here = Path(__file__).parent
    for name in ("heinzel", "heinzel.modules", "heinzel.modules.heinzel"):
        package = ModuleType(name)
        package.__path__ = []
        sys.modules[name] = package
    for name, path in (("_thing_reader", here.parent / "_thing_reader.py"), ("_making", here / "__init__.py")):
        inside = [str(here)] if name == "_making" else None
        whole = f"heinzel.modules.heinzel.{name}"
        spec = importlib.util.spec_from_file_location(whole, path, submodule_search_locations=inside)
        if spec is None or spec.loader is None:
            raise SystemExit(2)
        module = importlib.util.module_from_spec(spec)
        sys.modules[whole] = module
        setattr(sys.modules["heinzel.modules.heinzel"], name, module)
        spec.loader.exec_module(module)


def main() -> None:
    """Do the one thing that was asked."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (SECONDS, SECONDS))
    _named()
    from heinzel.modules.heinzel._thing_reader import watch  # noqa: PLC0415 - it has its name only now

    threading.Thread(target=watch, daemon=True).start()
    from heinzel.modules.heinzel._making.work import do  # noqa: PLC0415 - as above

    answer = json.dumps(do(json.loads(sys.stdin.buffer.read())))
    # The answer goes to hz's pipe, never a terminal: hz started this child with captured output.
    with open(1, "w", encoding="utf-8", errors="replace", closefd=False) as pipe:
        pipe.write(answer)


if __name__ == "__main__":
    main()
