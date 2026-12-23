"""Run `hz ARGS` in this interpreter and record which modules of hz it loads once uv replaces its files.

`python -I after_swap.py OUT ARGS...`, with the Python of an installed hz. OUT then holds, as JSON, the exit code, the
modules loaded from the moment `uv tool install` started, and those of them that could not be loaded.
"""

import json
import sys
from pathlib import Path


def main() -> None:
    out, *arguments = sys.argv[1:]
    replaced: list[str] = []
    after: list[str] = []

    def audit(event: str, args: tuple[object, ...]) -> None:
        if event == "subprocess.Popen":
            command = [str(part) for part in args[1]] if isinstance(args[1], list | tuple) else [str(args[1])]
            if Path(command[0]).name in {"launchctl", "systemctl"}:
                msg = "a test never reaches the service manager"
                raise PermissionError(msg)
            if command[1:3] == ["tool", "install"]:
                replaced.append(command[0])
        elif event == "import" and replaced and str(args[0]).partition(".")[0] == "heinzel":
            after.append(str(args[0]))

    from heinzel.heads.cli import main as hz

    sys.addaudithook(audit)
    sys.argv = ["hz", *arguments]
    code: object = 0
    try:
        hz()
    except SystemExit as exc:
        code = exc.code
    loaded = list(dict.fromkeys(after))
    failed = [name for name in loaded if name not in sys.modules]
    result = {"code": code or 0, "replaced": len(replaced), "after": loaded, "failed": failed}
    Path(out).write_text(json.dumps(result))


if __name__ == "__main__":
    main()
