"""What a work session may do, as rules for the macOS sandbox (ADR 0192, 4): closed by default, and each opening named.

The rules are one constant text for a given number of toolchain folders. Every path, the gate's port and the session's
mark are parameters of `sandbox-exec`, never part of the text, so no path can say something in the profile's language.
The last rule that fits an act decides it.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass

SYSTEM = (
    "/bin",
    "/sbin",
    "/usr/bin",
    "/usr/sbin",
    "/usr/lib",
    "/usr/libexec",
    "/usr/share",
    "/System/Library",
    "/System/Cryptexes",
    "/System/Volumes/Preboot/Cryptexes",
)
"""The system's own programs and libraries. Not `/System/Volumes/Data`: that is a second name for everything."""
SYSTEM_FILES = (
    "/",  # the names in it; the loader stops without
    "/dev/null",
    "/dev/zero",
    "/dev/random",
    "/dev/urandom",
    "/private/etc/localtime",
    "/private/etc/protocols",
    "/private/etc/services",
    "/private/var/select/sh",
    "/private/var/select/developer_dir",  # where Apple's tools are; to use them, that folder must be a toolchain
    "/private/var/db/xcode_select_link",
)
LINKS = ("/etc", "/tmp", "/var")  # noqa: S108 - names in rules: the system's links to `/private`
SYSTEM_FACTS = ("kern.hostname", "kern.osrelease", "kern.ostype", "kern.version")
"""What a program may ask the kernel, beside the hardware: without these four, `uname` fails."""
CALLS = (
    "SYS_fsgetpath",
    "217",
    "SYS_searchfs",
    "SYS_proc_rlimit_control",
    "SYS_shmget",
    "SYS_msgget",
    "SYS_semget",
    "SYS_shmsys",
    "SYS_msgsys",
    "SYS_semsys",
    "SYS_renameatx_np",
)
"""System calls that the sandbox lets through without a question. 217 is `fsgetpath_ext`, which older systems lack. The
three before the last are an older way to the three before them. The last one swaps two files, and then the sandbox
does not ask what comes in: a link would get into git's data. A plain rename is another call and stays."""
GIT_FILES = (
    "HEAD|ORIG_HEAD|FETCH_HEAD|MERGE_HEAD|CHERRY_PICK_HEAD|REVERT_HEAD|AUTO_MERGE|MERGE_MODE|MERGE_MSG|SQUASH_MSG"
    "|COMMIT_EDITMSG|TAG_EDITMSG|index|packed-refs|packed-refs[.]new|next-index-[0-9]+|index[.]stash[.][0-9]+"
)
"""The files git writes beside `objects`, `refs` and `logs`. Left out on purpose, because git runs or follows what they
say, also for hz or the person later: `config`, `config.worktree`, `hooks`, `info`, `commondir`, `modules`, `worktrees`
and a rebase's todo list with its `exec` lines."""


@dataclass(frozen=True, slots=True)
class Rule:
    """One rule of the boundary: its name in tests and refusals, and its text."""

    name: str
    text: str


def _each(kind: str, values: Sequence[str]) -> str:
    return " ".join(f'({kind} "{value}")' for value in values)


def _own(name: str) -> str:
    """Everything below a folder, not the folder itself: one that could be moved away could come back as another."""
    return f'(require-all (subpath (param "{name}")) (require-not (literal (param "{name}"))))'


def rules(toolchains: int) -> tuple[Rule, ...]:
    """The boundary for a session with this many toolchain folders, in the order the sandbox reads them."""
    tools = tuple(f"TOOL{number}" for number in range(toolchains))
    folders = ("WORK", "TEMP", "GIT", "BORROWED", "PROGRAM", *tools)
    return (
        Rule("closed by default", "(version 1)\n(deny default)"),
        # `deny default` leaves these open: which programs run; the calls below, which name a file by its number,
        # set limits for other programs and make objects that outlive one; and the number that tells this Mac.
        Rule("other programs", "(deny process-info*)\n(allow process-info* (target same-sandbox))"),
        Rule("calls no rule is asked for", f"(deny syscall-unix (syscall-number {' '.join(CALLS)}))"),
        Rule("this Mac's numbers", "(deny iokit-get-properties)"),
        Rule("start programs", "(allow process-fork)"),
        Rule("signal its own", "(allow signal (target same-sandbox))"),
        Rule(
            "facts of the system",
            f'(allow sysctl-read (sysctl-name-prefix "hw.") {_each("sysctl-name", SYSTEM_FACTS)})',
        ),
        Rule("the system's programs", f"(allow process-exec* file-read* {_each('subpath', SYSTEM)})"),
        Rule(
            "the system's files",
            f'(allow file-read* {_each("literal", SYSTEM_FILES)} (subpath "/private/etc/ssl") '
            '(subpath "/private/var/db/timezone"))\n(allow file-write-data (literal "/dev/null"))',
        ),
        Rule(
            "the way to its folders",
            f"(allow file-read-metadata {_each('literal', LINKS)} "
            + " ".join(f'(path-ancestors (param "{name}"))' for name in folders)
            + ")",
        ),
        Rule(
            "toolchains",
            '(allow process-exec* file-read* (literal (param "PROGRAM")) '
            + " ".join(f'(subpath (param "{name}"))' for name in tools)
            + ")",
        ),
        Rule(
            "worktree",
            f'(allow process-exec* file-read* (subpath (param "WORK")))\n(allow file-write* {_own("WORK")})',
        ),
        Rule(
            "temporary folder",
            f'(allow process-exec* file-read* (subpath (param "TEMP")))\n(allow file-write* {_own("TEMP")})',
        ),
        Rule("git data", '(allow file-read* (subpath (param "GIT")) (subpath (param "BORROWED")))'),
        Rule(
            "commit",
            "(allow file-write* "
            + " ".join(
                f'(require-all (subpath (string-append (param "GIT") "/{name}")) '
                f'(require-not (literal (string-append (param "GIT") "/{name}"))))'
                for name in ("objects", "refs", "logs")
            )
            + f'\n  (require-all (subpath (param "GIT")) (regex #"/({GIT_FILES})([.]lock)?$")))',
        ),
        # A link here, or a folder moved here with links in it, would lead a later git, outside, to write its index or a
        # log into any file of the person. So a session makes only files here; `prepare_git` made the folders.
        Rule(
            "only files in git data",
            '(deny file-write-create (require-all (subpath (param "GIT")) (require-not (vnode-type REGULAR-FILE))))',
        ),
        # Where git looks for objects: the next reader, outside, would take them from any repository of the person.
        Rule("other object stores", '(deny file-write* (subpath (string-append (param "GIT") "/objects/info")))'),
        # Git reads a config wherever it finds this name, and runs what it says (`core.fsmonitor`): also below the
        # worktree, as a submodule. In the temporary folder too, or a whole folder could be moved over from there.
        Rule("no other repository", r'(deny file-write* (regex #"/[.][gG][iI][tT](/|$)"))'),
        Rule("the gate", '(allow network-outbound (remote tcp (string-append "localhost:" (param "PORT"))))'),
        # Nothing has this name. That this sandbox alone may ask for it is how hz knows the session's processes.
        Rule("the mark", '(allow mach-lookup (global-name (param "MARK")))'),
    )


def profile(rules_: Sequence[Rule]) -> str:
    """The profile's text."""
    return "\n".join(rule.text for rule in rules_) + "\n"


def digest(*parts: str) -> str:
    """One digest over several texts, each with its length, so no two lists of texts share one."""
    total = hashlib.sha256()
    for part in parts:
        data = part.encode()
        total.update(f"{len(data)}:".encode() + data)
    return total.hexdigest()
