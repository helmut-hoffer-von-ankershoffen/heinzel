"""What a command finds when a job works in the folder its person chose: programs, git, its variables (ADR 0224).

It stands behind the same fence as every command of a Heinzel (`_command_fence`), with other openings: this one folder,
all of it, with its hidden files; the programs a person installed for themself, to read; a place for what tools like uv
and npm put aside, for as long as the run goes on; and web servers. Not the shared folder, not the notes, no other
folder of the person, and nothing of hz.

A rehearsal has a copy of the folder instead, no network and no sign-in (`_folder_rehearsal`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._job_commands",
]

import json
import os
import pwd
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Final

from heinzel.modules.heinzel import _command_fence as fence
from heinzel.modules.heinzel import _command_signs as signs
from heinzel.modules.heinzel._job_commands import folder_problem, same

PROGRAMS: Final = (
    *(".local/bin", ".local/share/uv/python", ".local/share/uv/tools", ".cargo/bin", ".rustup/toolchains"),
    *(".nvm/versions", ".bun/bin", ".deno/bin", "go/bin"),
)
"""Where people keep the programs they installed for themself: a command reads these and changes none. Never the folders
above them, for some tools keep their sign-ins there."""
_BINS: Final = (".local/bin", ".cargo/bin", ".bun/bin", ".deno/bin", "go/bin")
_NOT_IN: Final = ("Library", "Applications", "Heinzel")
"""Folders of the home folder in which other programs, or hz's shared things, live."""
_CONFIG: Final = 256 * 1024
_SERVERS: Final = 20
"""Servers of each kind that a folder can have; what stands behind them in its settings gets no sign-in."""
_LONGEST_NAME: Final = 253
"""As long as the name of a server can be, also with who signs in there; a longer one is left out."""
_URL: Final = re.compile(r"^[ \t]*(?:push)?url[ \t]*=[ \t]*\"?([^\"\s]+)\"?[ \t\r]*$", re.IGNORECASE | re.MULTILINE)
"""One line of git's settings. Nothing in it runs over the end of the line: over many blank ones that takes minutes."""
_WEB: Final = re.compile(r"https://(?:[^@/\s]*@)?([A-Za-z0-9.-]+(?::\d+)?)/")
_SSH: Final = re.compile(r"ssh://((?:[\w.-]+@)?[A-Za-z0-9.-]+(?::\d+)?)/")
_SHORT: Final = re.compile(r"((?:[\w.-]+@)?[A-Za-z0-9.-]+):(?!//)\S+")
"""The short way git writes an address for ssh, `git@example.org:garden/plan.git`."""


# The folder --------------------------------------------------------------------------------------------------------


def problem(folder: str, own: Iterable[Path]) -> str:
    """Why no job can work in this folder now, in plain words; empty when one can. `own`: hz's own places."""
    if why := folder_problem(folder):
        return why
    place, home = Path(folder), Path.home().resolve()
    at_home = _below(place, home)
    inside = place.parts[1:] if at_home is None else at_home
    if any(part.startswith(".") for part in inside):
        return "hz opens no hidden folder to a job: keys and passwords are often there."
    if taken := next((name for name in _NOT_IN if _below(place, home / name) is not None), ""):
        return f"In ~/{taken} other programs keep their things; choose a folder of your own."
    held = {
        each.resolve() for each in (*own, *fence.toolchains(), Path("/usr"), Path("/System"), Path("/Applications"))
    }
    if any(_below(place, each) is not None or _below(each, place) is not None for each in held):
        return "hz itself, or programs of this Mac, live in this folder; choose another one."
    if (place / ".git").is_file():
        return "This folder is a second working copy of another git repository; choose the repository itself."
    return ""


def _below(place: Path, top: Path) -> tuple[str, ...] | None:
    """The way from `top` down to `place`, empty for `top` itself; None when it is not in there.

    It compares the folders themselves and not their names: a Mac opens `library` as `Library`, and has a second way to
    every disk.
    """
    return next((place.parts[len(up.parts) :] for up in (place, *place.parents) if same(up, top)), None)


def servers(folder: Path) -> dict[str, list[str]]:
    """The servers of the folder's git remotes, as git names them: of `https` and of `ssh`."""
    found: dict[str, dict[str, None]] = {"https": {}, "ssh": {}}
    try:
        file = os.open(folder / ".git/config", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(file, "rb") as config:
            text = config.read(_CONFIG).decode("utf-8", "replace")
    except OSError:
        return {}
    for url in _URL.findall(text):
        for kind, looks in (("https", _WEB), ("ssh", _SSH)):
            if match := looks.match(url):
                found[kind][match[1]] = None
        if "://" not in url and (short := _SHORT.fullmatch(url)):
            found["ssh"][short[1]] = None
    real = {kind: [name for name in names if len(name) <= _LONGEST_NAME] for kind, names in found.items()}
    return {kind: names[:_SERVERS] for kind, names in real.items() if names}


# What a command finds ----------------------------------------------------------------------------------------------


def openings(folder: Path, home: Path, cache: Path, *, network: bool, signs_in: bool) -> fence.Openings:
    """All it may use."""
    person = Path.home()
    programs = [each.resolve() for name in PROGRAMS if (each := person / name).is_dir()]
    if signs_in:
        programs.append(_python().parent.parent)
    return fence.Openings(
        home,
        change=(folder, cache),
        look=tuple(dict.fromkeys(programs)),
        network=network,
        signs=home / signs.PLACE if signs_in else None,
    )


def _python() -> Path:
    """The interpreter below hz, without hz's own packages: it runs what asks for a sign-in."""
    return Path(getattr(sys, "_base_executable", "") or sys.executable).resolve()


def lay_out(home: Path, *, signs_in: bool) -> None:
    """Put into the home of a command who its person is for git, and the program that signs in."""
    place = home / ".gitconfig"
    said = "".join(f"\t{name} = {json.dumps(value, ensure_ascii=False)}\n" for name, value in _who().items())
    text = f"[user]\n{said}" if said else ""
    if signs_in:
        python, program = home / "bin" / f"{signs.PROGRAM}.py", home / "bin" / signs.PROGRAM
        python.parent.mkdir(mode=0o700, exist_ok=True)
        python.write_text(signs.ASKS, encoding="utf-8")
        program.write_text(
            f'#!/bin/sh\nexec {shlex.quote(str(_python()))} -I -S -B "$HOME/bin/{python.name}" "$@"\n', encoding="utf-8"
        )
        program.chmod(0o700)
        text += f'[credential]\n\thelper =\n\thelper = "!{signs.PROGRAM} credential"\n'
    place.write_text(text, encoding="utf-8")


def _who() -> dict[str, str]:
    """The name and address the person gave git for all repositories; a repository of its own may say another."""
    found = dict[str, str]()
    if (git := own_git()) is None:
        return found
    for name in ("name", "email"):
        try:
            said = subprocess.run(  # noqa: S603 - the person's git, asked for one of their settings outside any folder
                [git, "config", "--global", "--get", f"user.{name}"],
                cwd="/",
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if said.returncode == 0 and (value := said.stdout.decode("utf-8", "replace").strip()) and value.isprintable():
            found[name] = value
    return found


def own_git() -> str | None:
    """The git hz itself asks, outside the fence; never one from the folder."""
    return shutil.which("git", path=os.pathsep.join(fence.FOLDERS))


def environment(  # noqa: PLR0913 - what differs between two runs
    home: Path, folder: Path, cache: Path, *, network: bool, run: str, rehearsal: bool
) -> dict[str, str]:
    """The whole of it; nothing hz holds, and no line to the person's ssh agent, is in there."""
    person, name = Path.home(), pwd.getpwuid(os.getuid()).pw_name
    found = [str((person / each).resolve()) for each in _BINS if (person / each).is_dir()]
    found += [each for each in fence.FOLDERS if Path(each).is_dir()]
    apple = fence.apple_tools(found)  # it adds to `found`, so before PATH is put together
    real = fence.certificates() if network else None
    told = ("SSL_CERT_FILE", "CURL_CA_BUNDLE", "GIT_SSL_CAINFO", "REQUESTS_CA_BUNDLE") if real is not None else ()
    pythons = (person / ".local/share/uv/python").resolve()
    return {
        "PATH": os.pathsep.join([str(home / "bin"), *found]),
        "HOME": str(home),
        "TMPDIR": str(home),
        "USER": name,
        "LOGNAME": name,
        "LANG": os.environ.get("LANG") or "en_US.UTF-8",
        "TERM": "dumb",
        "PAGER": "cat",
        "GIT_PAGER": "cat",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_SSH_COMMAND": f"{signs.PROGRAM} ssh",
        "GIT_SSH_VARIANT": "ssh",
        "FOLDER": str(folder),
        "XDG_CACHE_HOME": str(cache),
        "UV_CACHE_DIR": str(cache / "uv"),
        "PIP_CACHE_DIR": str(cache / "pip"),
        "npm_config_cache": str(cache / "npm"),
        "HEINZEL_RUN": run,
        **apple,
        **({"HEINZEL_REHEARSAL": "1"} if rehearsal else {}),
        **({"UV_PYTHON_INSTALL_DIR": str(pythons)} if pythons.is_dir() else {}),
        **({"TZ": os.environ["TZ"]} if os.environ.get("TZ") else {}),
        **dict.fromkeys(told, str(real)),
    }


__all__ = ["PROGRAMS", "environment", "lay_out", "openings", "own_git", "problem", "servers"]
