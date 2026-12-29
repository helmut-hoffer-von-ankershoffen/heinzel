"""What a person's card shows of the program behind an MCP server: its name and arguments, without a value (ADR 0197).

The person sees what they said yes to, and somebody who looks over their shoulder no key. An argument stands there only
when it is surely none: the name of an option, a package or file to run, a word every such line has. All else is four
dots, also what is only perhaps a key. The AI gets none of it, neither this line nor what stands behind the dots.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._entry_keys",
]

import re
import shlex
from collections.abc import Iterable, Mapping, Sequence
from pathlib import PurePath
from typing import Final, cast
from urllib.parse import urlsplit

from heinzel.modules.system.claude._entry_keys import looks_like_a_key, names_a_key

HIDDEN: Final = "••••"
_RUNNERS: Final = frozenset(
    {"bun", "bunx", "cmd", "deno", "docker", "node", "npm", "npx", "pipx", "pnpm", "podman", "python", "python3", "uv"}
    | {"uvx", "yarn"}
)
_WORDS: Final = _RUNNERS | {"dlx", "exec", "mcp", "run", "serve", "server", "sse", "start", "stdio", "tool", "x"}
_OPTION: Final = re.compile(r"-[A-Za-z]|--[A-Za-z][A-Za-z-]{0,30}")
_ALONE: Final = frozenset(
    {"-i", "--init", "--interactive", "-m", "--no-install", "-q", "--quiet", "--rm", "--silent", "--stdio", "-u", "-y"}
    | {"--from", "--package", "--yes"}
)
"""An option without a value of its own, or whose value is the program."""
_TO_RUN: Final = re.compile(r"@?[A-Za-z][\w.-]*(?:/[\w.-]+)*(?::[\w.-]+)?(?:@[\w.^~-]+)?")
_FILE: Final = re.compile(r"(?:~|\.{1,2})?(?:/[\w.@+ -]+)+")


def _plain(argument: str) -> bool:
    """Whether no part of it looks like a key or names one."""
    return not any(names_a_key(part) or looks_like_a_key(part) for part in re.split(r"[/:@.]", argument))


def _address(argument: str) -> str:
    """An address as far as its host; who signs in, the path and the rest may be a key."""
    try:
        url = urlsplit(argument)
        host = f"{url.hostname}:{url.port}" if url.port else url.hostname
    except ValueError:
        return HIDDEN
    if not host or not url.scheme.isalpha():
        return HIDDEN
    who = f"{HIDDEN}@" if "@" in url.netloc else ""
    more = f"/{HIDDEN}" if url.path.strip("/") or url.query or url.fragment else ""
    return f"{url.scheme}://{who}{host}{more}"


def _shown(arguments: Iterable[str], *, runs: bool) -> Iterable[str]:
    """Each argument as the card has it; `runs`: the first that is no option is what is run, such as a package.

    Yields:
        The argument, or the dots.
    """
    option = ""
    for argument in arguments:
        name, given, _ = argument.partition("=")
        if _OPTION.fullmatch(name) and not (option and names_a_key(option) and not name.startswith("--")):
            yield f"{name}={HIDDEN}" if given else name
            option = "" if given or name in _ALONE else name
            continue
        if option:
            shown = HIDDEN
        elif argument in _WORDS:
            shown = argument
        elif "://" in argument:
            shown = _address(argument)
        else:
            # A word after what is run may be anything; a file or folder is what the person wants to see.
            seen = _FILE.fullmatch(argument) or (runs and _TO_RUN.fullmatch(argument))
            shown, runs = argument if seen and _plain(argument) else HIDDEN, False
        option = ""
        yield shown


def on_the_card(command: str, arguments: Sequence[str]) -> str:
    """The program and its arguments in one line, with four dots for each that may be a key."""
    program = PurePath(command).name
    name = program if _TO_RUN.fullmatch(program) and _plain(program) else HIDDEN
    return " ".join([name, *_shown(arguments, runs=program in _RUNNERS)])


def behind(entry: Mapping[str, object]) -> str:
    """What a server's entry says is started or reached, as the card has it."""
    if command := entry.get("command"):
        return on_the_card(str(command), _arguments(entry))
    if connector := entry.get("connector"):
        return f"{connector}, {entry.get('host')}"
    address = entry.get("url")
    return _address(address) if isinstance(address, str) else ""


def written(entry: Mapping[str, object]) -> str:
    """The same as it is written there, whatever it holds: for the eyes of the person alone."""
    command = entry.get("command")
    if entry.get("connector"):
        return behind(entry)
    return shlex.join([str(command), *_arguments(entry)]) if command else str(entry.get("url") or "")


def _arguments(entry: Mapping[str, object]) -> list[str]:
    given = entry.get("args")
    return [str(each) for each in cast("list[object]", given)] if isinstance(given, list) else []


__all__ = ["HIDDEN", "behind", "on_the_card", "written"]
