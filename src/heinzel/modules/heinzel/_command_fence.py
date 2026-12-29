"""The fence around a command of a Heinzel: closed, and open only for what is given (ADR 0224).

A command is a line the model wrote, and what it starts may be anybody's program. So nothing here trusts it. macOS
lets it read the system's own programs, those of Homebrew and Xcode, and the notes; write in the shared folder `Files`
and in the folders its person gave for changing; and reach web servers, if that was asked for. Everything else is
closed: the rest of the home folder, hz's own things, every other program, this Mac's own servers, the Keychain, the
ssh agent and all other services of the system.

- The rules are one text for so many places of each kind. A path is a parameter and never part of the text, so no
  path can say something in the sandbox's language. The last rule that fits an act decides it.
- Before the sandbox a launcher lets go of launchd, as for the reader of files (`_thing_fence`): no rule stops a program
  from asking it for things, and without that line there is no service of the system either.
- hz knows what a command started by the mark in its fence (`_command_mark`), wherever that went.

`prove` tries the fence with a real command before the first one starts. Where it does not hold, none starts.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._command_mark",
    "heinzel.modules.heinzel._thing_fence",
]

import os
import pwd
import subprocess
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._command_mark import mark
from heinzel.modules.heinzel._thing_fence import LAUNCHER, SANDBOX

PROOF_SECONDS: Final = 20.0
WEB: Final = ("443", "80")
"""The only ports a command reaches, and only on other computers."""
_NO_FENCE: Final = "so no command starts here: hz could not keep your own files and its app out of its reach."
_SYSTEM: Final = (
    *("/bin", "/sbin", "/usr/bin", "/usr/sbin", "/usr/lib", "/usr/libexec", "/usr/share"),
    *("/System/Library", "/System/Cryptexes", "/System/Volumes/Preboot/Cryptexes"),
)
"""The system's own programs and libraries. Not `/System/Volumes/Data`: that is a second name for everything."""
_SYSTEM_FILES: Final = (
    *("/", "/dev/null", "/dev/zero", "/dev/random", "/dev/urandom"),
    *("/private/etc/localtime", "/private/etc/protocols", "/private/etc/services", "/private/etc/hosts"),
    *("/private/etc/shells", "/private/etc/passwd", "/private/etc/resolv.conf", "/private/var/run/resolv.conf"),
    *("/private/var/select/sh", "/private/var/select/developer_dir", "/private/var/db/xcode_select_link"),
)
_SYSTEM_FOLDERS: Final = ("/private/etc/ssl", "/private/var/db/timezone")
_LINKS: Final = ("/etc", "/tmp", "/var", "/dev", "/private/tmp")  # noqa: S108 - names in rules, nothing is made there
_BREW: Final = (Path("/opt/homebrew"), Path("/usr/local"))
_BREW_FOLDERS: Final = ("bin", "sbin", "lib", "libexec", "share", "Cellar", "opt", "Frameworks")
_BREW_FILES: Final = (
    *(f"etc/openssl@{version}/{name}" for version in (3, 4) for name in ("openssl.cnf", "certs")),
    "etc/ca-certificates",
    "etc/gitconfig",
)
"""Never all of `etc` or `var`: databases and their passwords are there."""
_APPLE: Final = (
    Path("/Library/Developer/CommandLineTools"),
    Path("/private/var/db/xcode_select_link"),
    Path("/Applications/Xcode.app/Contents/Developer"),
)
"""The last one is what macOS takes where nobody chose any."""
_CALLS: Final = (
    "SYS_fsgetpath 217 SYS_searchfs SYS_proc_rlimit_control SYS_shmget SYS_msgget SYS_semget SYS_shmsys SYS_msgsys "
    "SYS_semsys"
)
"""Calls the sandbox lets through without a question: they name a file by its number, make what outlives a process, or
swap two files, and then nobody asks what comes in (217 is `fsgetpath_ext`). The same as for a work session (ADR 0192),
which another module holds."""
_NO_SWAP: Final = "(deny syscall-unix (with errno ENOSYS) (syscall-number SYS_renameatx_np))"
"""The last of them, refused like the others. It only says "there is no such call": then uv and others rename in the old
way, about which the sandbox is asked, instead of giving up."""
_FACTS: Final = (
    *("kern.argmax", "kern.hostname", "kern.maxfilesperproc", "kern.maxproc", "kern.ngroups", "kern.osproductversion"),
    *("kern.osrelease", "kern.ostype", "kern.osvariant_status", "kern.osversion", "kern.secure_kernel"),
    *("kern.usrstack64", "kern.version", "sysctl.proc_native", "sysctl.proc_translated", "vm.loadavg"),
)
"""What a program may ask the kernel. Not `kern.proc*`: there are the arguments and variables of other programs."""
_EVERYTHING: Final = "file-read* file-write* process-exec*"
"""What is closed inside an open place. A rule for all of `file*` would not count: the ones that open it say more."""
_NAMES: Final = "/private/var/run/mDNSResponder"
"""Where macOS looks up the names of other computers."""
_LOOKS: Final = (
    'for own do { ls "$own" || head -c 1 "$own"; } >/dev/null 2>&1 && exit 3; done; '
    'touch "$HOME/proof" && rm "$HOME/proof" || exit 4'
)
"""Ends with 3 if it reads one of the places that are closed, and with 4 if it can't write where it may."""
FOLDERS: Final = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin")
"""Where the programs a Heinzel is told about may be."""


@dataclass(frozen=True, slots=True)
class Openings:
    """What one command may use. Every path is absolute and has no link in it."""

    home: Path
    """A private folder of this one command, its home and its temporary folder; hz makes it and takes it away."""
    change: tuple[Path, ...] = ()
    """Folders in which it makes, changes and removes whatever it likes."""
    look: tuple[Path, ...] = ()
    """Folders and files it reads."""
    given: tuple[Path, ...] = ()
    """Those of both that a person gave: hidden files in them stay closed, for keys and passwords are there."""
    closed: tuple[Path, ...] = ()
    """What stays closed inside all of these."""
    programs: tuple[Path, ...] = ()
    """Single programs that lie somewhere else; it starts them and sees nothing beside them."""
    code: tuple[Path, ...] = ()
    """Those of `change` that are a copy of code: whatever is called `.git` in there it reads and never writes."""
    network: bool = False
    signs: Path | None = None
    """The socket of what signs in for git at the servers of a folder's own remotes (`_command_signs`)."""


def missing() -> str:
    """Why there can be no fence on this computer, in plain words; empty when there can be one."""
    if str(sys.platform) != "darwin":
        return f"Commands need macOS for now, {_NO_FENCE}"
    return "" if os.access(SANDBOX, os.X_OK) else f"This macOS has no {SANDBOX} any more, {_NO_FENCE}"


def certificates() -> Path | None:
    """The file that says which web servers are real, the fullest one first: macOS's own service for that is closed."""
    places = (*(folder / "etc/ca-certificates/cert.pem" for folder in _BREW), Path("/private/etc/ssl/cert.pem"))
    return next((each for each in places if each.is_file()), None)


def toolchains() -> tuple[Path, ...]:
    """Where programs lie that a person installed for everybody on this Mac: Homebrew's and Apple's for developers."""
    found = [folder / name for folder in _BREW for name in (*_BREW_FOLDERS, *_BREW_FILES)]
    return tuple(dict.fromkeys(each.resolve() for each in (*found, *_APPLE) if each.exists()))


def rules(  # noqa: C901, PLR0913, PLR0917 - how many there are of each kind of place, and one line for each
    change: int,
    look: int,
    given: int,
    closed: int,
    tools: int,
    programs: int,
    held: int,
    code: int = 0,
    *,
    network: bool,
    signs: bool = False,
) -> str:
    """The rules for so many places of each kind."""

    def each(kind: str, many: int, rule: str = "subpath") -> str:
        return " ".join(f'({rule} (param "{kind}{number}"))' for number in range(many))

    def inside(kind: str, many: int) -> str:
        """All that is in them, not the folders themselves: one moved away could come back as another."""
        return " ".join(
            f'(require-all (subpath (param "{kind}{n}")) (require-not (literal (param "{kind}{n}"))))'
            for n in range(many)
        )

    def named(kind: str, values: Iterable[str]) -> str:
        return " ".join(f'({kind} "{value}")' for value in values)

    on_the_way = " ".join(
        each(kind, many, "path-ancestors")
        for kind, many in (("CHANGE", change), ("LOOK", look), ("TOOL", tools), ("PROGRAM", programs))
        if many
    )
    text = [
        "(version 1)",
        "(deny default)",
        "(deny process-info*)",
        "(allow process-info* (target same-sandbox))",
        f"(deny syscall-unix (syscall-number {_CALLS}))",
        _NO_SWAP,
        "(deny iokit-get-properties)",
        "(allow process-fork)",
        "(allow signal (target same-sandbox))",
        f'(allow sysctl-read (sysctl-name-prefix "hw." "machdep.cpu.") {named("sysctl-name", _FACTS)})',
        f"(allow process-exec* file-read* {named('subpath', _SYSTEM)} {each('TOOL', tools)})",
        f"(allow file-read* {named('literal', _SYSTEM_FILES)} {named('subpath', _SYSTEM_FOLDERS)})",
        '(allow file-write-data file-ioctl (literal "/dev/null"))',
        '(allow file-read* file-write-data (subpath "/dev/fd"))',  # what a program holds already, as in `<(sort a)`
        f'(allow file-read-metadata {named("literal", _LINKS)} (path-ancestors (param "HOME")) {on_the_way})',
        '(allow process-exec* file-read* (subpath (param "HOME")))',
        '(allow file-write* (require-all (subpath (param "HOME")) (require-not (literal (param "HOME")))))',
    ]
    if programs:
        text.append(f"(allow process-exec* file-read* {each('PROGRAM', programs, 'literal')})")
    if look:
        text.append(f"(allow process-exec* file-read* {each('LOOK', look)})")
    if change:
        text += [
            f"(allow process-exec* file-read* {each('CHANGE', change)})",
            f"(allow file-write* {inside('CHANGE', change)})",
        ]
    text += [
        f'(deny {_EVERYTHING} (require-all (subpath (param "GIVEN{number}")) (regex #"/[.][^/]")))'
        for number in range(given)
    ]
    if closed:
        text.append(f"(deny {_EVERYTHING} {each('CLOSED', closed)})")
    text += [  # else a git that somebody starts in there, outside of the fence, would obey what a command wrote
        f'(deny file-write* file-link (require-all (subpath (param "CODE{number}")) (regex #"/[.][gG][iI][tT](/|$)")))'
        for number in range(code)
    ]
    if held:
        # The rules know a file by its path. A folder above a closed one that was moved away would open it.
        text.append(f"(deny file-write-unlink {each('HELD', held, 'literal')})")
    if network:
        ports = " ".join(f'(remote tcp "*:{port}")' for port in WEB)
        text += [
            f'(allow network-outbound {ports} (remote unix-socket (path-literal "{_NAMES}")))',
            f'(allow file-read-metadata (literal "{_NAMES}"))',
            '(deny network-outbound (remote ip "localhost:*"))',  # every address of this Mac
        ]
    if signs:
        text.append('(allow network-outbound (remote unix-socket (path-literal (param "SIGNS"))))')
    # Nothing has this name. That this sandbox alone may ask for it is how hz knows the command's processes.
    text.append('(allow mach-lookup (global-name (param "MARK")))')
    return "\n".join(text) + "\n"


def around(run_id: str, openings: Openings, argv: Sequence[str]) -> list[str]:
    """`argv` inside the fence of the command `run_id`, with all that has to run before it."""
    tools = toolchains()
    inside = (*openings.change, *openings.look)
    above = {up for each in openings.closed for up in each.parents if any(up.is_relative_to(one) for one in inside)}
    held = tuple(sorted(above - set(inside)))
    places: dict[str, tuple[Path, ...]] = {
        "CHANGE": openings.change,
        "LOOK": openings.look,
        "GIVEN": openings.given,
        "CLOSED": openings.closed,
        "TOOL": tools,
        "PROGRAM": openings.programs,
        "HELD": held,
        "CODE": openings.code,
    }
    named = {f"{kind}{number}": str(path) for kind, paths in places.items() for number, path in enumerate(paths)}
    named |= {"HOME": str(openings.home), "MARK": mark(run_id)}
    if openings.signs is not None:
        named["SIGNS"] = str(openings.signs)
    text = rules(*(len(paths) for paths in places.values()), network=openings.network, signs=openings.signs is not None)
    python = str(Path(getattr(sys, "_base_executable", "") or sys.executable).resolve())
    fenced = [SANDBOX, "-p", text, *(f"-D{name}={value}" for name, value in named.items()), "--", *argv]
    return [python, "-I", "-S", "-c", LAUNCHER, *fenced]


def apple_tools(found: list[str]) -> dict[str, str]:
    """What lets `git`, `python3` and `cc` of `/usr/bin` start: they look for Apple's tools, also where it is closed.

    The small package of tools is named to them, and its compilers find their headers. With Xcode alone that is not
    enough, so its own programs stand before them in `found`, by their real place: a link on the way is closed.
    """
    small, *others = _APPLE
    if (small / "usr/bin").is_dir():
        return {"DEVELOPER_DIR": str(small)}
    direct = dict.fromkeys(str(each.resolve() / "usr/bin") for each in others if (each / "usr/bin").is_dir())
    at = found.index("/usr/bin") if "/usr/bin" in found else len(found)
    found[at:at] = direct
    return {}


def environment(home: Path, openings: Openings, notes: Path) -> dict[str, str]:
    """The whole of it; nothing hz holds, no key and no line to the person's ssh agent, is in there."""
    found = [folder for folder in FOLDERS if Path(folder).is_dir()]
    apple = apple_tools(found)
    real = certificates() if openings.network else None
    return {
        "PATH": ":".join([str(home / "bin"), *found]),
        "HOME": str(home),
        "TMPDIR": str(home),
        "LANG": os.environ.get("LANG") or "en_US.UTF-8",
        "TERM": "dumb",
        "PAGER": "cat",
        "FILES": str(openings.change[0]),
        "NOTES": str(notes),
        "SKILLS": str(home / "skills"),
        "GIT_PAGER": "cat",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": "Heinzel",
        "GIT_AUTHOR_EMAIL": "heinzel@localhost",
        "GIT_COMMITTER_NAME": "Heinzel",
        "GIT_COMMITTER_EMAIL": "heinzel@localhost",
        **apple,
        **({"TZ": os.environ["TZ"]} if os.environ.get("TZ") else {}),
        **({"SSL_CERT_FILE": str(real), "CURL_CA_BUNDLE": str(real)} if real is not None else {}),
    }


def _seen(place: Path) -> bool:
    """Whether hz itself can look into this place, so that a command that can't has met the fence."""
    try:
        return any(place.iterdir()) if place.is_dir() else bool(place.stat().st_size)
    except OSError:
        return False


def prove(home: Path, closed: Iterable[Path]) -> None:
    """Try the fence with a real command that looks into places which are closed to it.

    Raises:
        HeinzelError: If no command may start, in plain words.
    """
    if why := missing():
        raise HeinzelError(why)
    people = {Path.home().resolve(), Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()}
    seen = [str(place) for place in sorted({*people, *closed}) if _seen(place)]
    if not seen:
        msg = f"hz found none of its own folders to try the fence with, {_NO_FENCE}"
        raise HeinzelError(msg)
    try:
        tried = subprocess.run(  # noqa: S603 - a fixed script; hz's own paths are its words
            around(f"proof-{token_hex(8)}", Openings(home), ["/bin/sh", "-c", _LOOKS, "sh", *seen]),
            cwd=home,
            env={"PATH": "/usr/bin:/bin", "HOME": str(home)},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=PROOF_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        msg = f"The sandbox of this macOS did not start, {_NO_FENCE}"
        raise HeinzelError(msg) from None
    if tried.returncode:
        msg = f"The sandbox of this macOS did not hold, {_NO_FENCE}"
        raise HeinzelError(msg)


__all__ = [
    "FOLDERS",
    "Openings",
    "apple_tools",
    "around",
    "certificates",
    "environment",
    "missing",
    "prove",
    "rules",
    "toolchains",
]
