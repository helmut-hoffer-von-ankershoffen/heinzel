"""What a scheduled task of Claude needs, and which of it a Heinzel has in a run of a job (ADR 0250).

Two sources: the tools somebody allowed the task for good, by Claude's names, and the words of its prompt. The second
is a guess from plain marks, such as an address or a path, and says so. A tool hz does not know is named as missing.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._job_place_models",
    "heinzel.modules.heinzel._job_places",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._shared_space",
]

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._job_models import Access, DataWord, May, MayRead
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._job_places import looked_up, places
from heinzel.modules.heinzel._job_reads import readable
from heinzel.modules.heinzel._shared_space import FILES, shared_folder
from heinzel.modules.heinzel._takeover_models import ClaudeTask, Need, NeedKind
from heinzel.services.core._outside import is_public

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

LONGEST: Final = 300
"""Seconds a run of a job may take; `_job_runs` ends it then."""
LIMITS: Final = (
    "A run ends after 5 minutes.",
    "If this Mac sleeps at its time, it runs once after it wakes up and says that it is late.",
    "Its report is in its chat each time. It sends a notice when something needs you.",
    "During the trial both run, so what they change or send happens twice.",
)
_LOOKS: Final = frozenset({"Read", "Glob", "Grep", "LS", "NotebookRead"})
_WRITES: Final = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
_QUIET: Final = frozenset({"TodoWrite", "ToolSearch", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet"})
_COMMANDS: Final = frozenset({"Bash", "BashOutput", "KillShell", "Monitor"})
_NOTICES: Final = frozenset({"PushNotification", "SendUserMessage"})
_DATA: Final[tuple[tuple[str, DataWord], ...]] = (
    ("gmail", "mail"),
    ("mail", "mail"),
    ("calendar", "calendar"),
    ("drive", "documents"),
    ("docs", "documents"),
    ("confluence", "documents"),
    ("notion", "documents"),
    ("jira", "work-items"),
    ("linear", "work-items"),
    ("atlassian", "work-items"),
)
_DATA_WORDS: Final[dict[DataWord, str]] = {
    "mail": "your mail",
    "calendar": "your calendar",
    "documents": "your documents",
    "work-items": "your work items",
}
_ONLY_CLAUDE: Final = {
    "computer-use": "working other apps on the screen",
    "claude-in-chrome": "working in your Chrome",
    "scheduled-tasks": "changing scheduled tasks of Claude",
}
_ONLINE: Final = frozenset({"curl", "wget", "gh", "ssh", "scp", "rsync", "ping", "dig", "npm", "pip", "uv", "brew"})
_PATH: Final = re.compile(r"(?<![\w:/.])(?:~|/Users/[^/\s]+)/[^\s\"'`<>|*?,;()\[\]]+")
_URL: Final = re.compile(r"https?://[^\s\"'`<>()\[\]]+")
_HOST: Final = re.compile(r"^https?://(?:[^/@\s]*@)?([^/:?#]+)")
_SEARCH: Final = re.compile(
    r"\b(?:search(?:es)? (?:the )?(?:web|internet|news)|web ?search|google for)\b", re.IGNORECASE
)
_ALERT: Final = re.compile(r"\b(?:alert|alarm)", re.IGNORECASE)
_NOTICE: Final = re.compile(r"\b(?:notif|notice|tell me|let me know|benachrichtig|sag mir)", re.IGNORECASE)
_MEMORY: Final = re.compile(
    r"\b(?:since (?:the )?last|last (?:time|run)|previous run|remember|state file|seit dem letzten|letztes mal)\b",
    re.IGNORECASE,
)
_MOST: Final = 12
_MOST_MAY: Final = 8
"""So many things fit into one yes (`Access`)."""
_FULL: Final = "One Heinzel uses eight things at most. Make two of it."


@dataclass(slots=True)
class Needs:
    """What a task needs, and what a yes to it would give."""

    lines: list[Need] = field(default_factory=list[Need])
    may: list[May] = field(default_factory=list["May"])

    def add(self, kind: NeedKind, what: str, says: str = "", *, has: bool) -> None:
        """One line; the same thing stands there once."""
        if all((each.kind, each.what) != (kind, what[:300]) for each in self.lines):
            self.lines.append(Need(kind=kind, what=what[:300], has=has, says=says[:600]))

    def gives(self, may: May) -> bool:
        """Put `may` into the yes; False when that is full, and then it is not in it."""
        there = {_named(each) for each in self.may}
        if _named(may) not in there and len(there) >= _MOST_MAY:
            return False
        self.may.append(may)
        return True

    def limits(self) -> list[str]:
        """What holds for every run, and for one that reads the person's data and looks elsewhere as well."""
        data = [each.what for each in self.lines if each.kind == "data" and each.has]
        if not data or not any(each.kind in {"web", "connector"} and each.has for each in self.lines):
            return [*LIMITS]
        return [*LIMITS, f"Once a run has read {' or '.join(data)}, it opens no page and asks no other place."]

    def access(self) -> Access:
        """All of `may`, each kind and each place once."""
        return Access(may=list({_named(each): each for each in self.may}.values()))


class Looking:
    """One look at a task, against what is here now."""

    def __init__(self, kernel: Kernel, crud: "SessionCrud", task: ClaudeTask) -> None:
        self._kernel, self._task, self._found = kernel, task, Needs()
        self._able = Commands.able(kernel, crud)
        self._tools = {each.name for each in task.tools}

    def needs(self, seconds: float | None = None) -> Needs:
        """Everything, the missing things first. `seconds`: how long the old one took at most lately."""
        self._commands()
        self._folders()
        self._web()
        self._connectors()
        self._told()
        if seconds is not None and seconds > LONGEST:
            says = "A Heinzel's run ends after 5 minutes. Make the task smaller, or give it to two jobs."
            self._found.add("length", f"about {round(seconds / 60)} minutes for a run", says, has=False)
        self._found.lines.sort(key=lambda each: each.has)
        return self._found

    def _commands(self) -> None:
        rules = [each.rule for each in self._task.tools if each.name in _COMMANDS]
        if not self._tools & _COMMANDS:
            return
        off = "" if self._able else "Heinzels run no commands on this Mac. Switch commands on in Settings."
        programs = list(dict.fromkeys(name for rule in rules if (name := _program(rule))))
        if not programs or "" in rules:
            says = off or "It runs them behind a fence: in its shared folder, and without the internet."
            self._found.add("command", "commands", says, has=self._able)
        for name in programs[:_MOST]:
            says = off or self._why_no(name)
            self._found.add("command", name, says, has=not says)

    @staticmethod
    def _why_no(name: str) -> str:
        if name in _ONLINE:  # nobody watches a run, so `_command_may` gives its commands no network
            return "It needs the internet, and in a job a command has none. Public pages it opens without a command."
        if shutil.which(name, path="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin") is None:
            return "hz doesn't find this program where a Heinzel's commands look for it."
        return ""

    def _folders(self) -> None:
        change = self._task.changes or bool(self._tools & _WRITES)
        named = [path for each in _PATH.findall(self._task.prompt)[:_MOST] if (path := _folder_of(each))]
        wanted = [*self._task.folders, *named]
        for path in dict.fromkeys(wanted):
            self._named_folder(path, change=change)
        if not wanted and self._tools & (_LOOKS | _WRITES):
            self._folder(None, change=change)

    def _named_folder(self, path: str, *, change: bool) -> None:
        """An agent may describe any text as a folder, such as one of a person who is not on this Mac."""
        try:
            place = Path(path).expanduser()
            place.resolve()
        except (OSError, RuntimeError, ValueError):
            self._found.add("folder", path, "This is no folder hz can find on this Mac.", has=False)
            return
        self._folder(place, change=change)

    def _folder(self, path: Path | None, *, change: bool) -> None:
        """A run reaches the shared folder and no other, also none that its person gave the Heinzel (ADR 0224)."""
        name, shared = str(path) if path is not None else "files", shared_folder(self._kernel.settings) / FILES
        if not self._able:
            says = "In a job a Heinzel reads files with commands, and these are off on this Mac."
            self._found.add("folder", name, says, has=False)
        elif path is not None and path.resolve().is_relative_to(shared.resolve()):
            says = f"It is in the shared folder: there it reads{' and changes' if change else ''} files."
            self._found.add("folder", name, says, has=True)
        else:
            says = f"In a job a Heinzel reaches only the shared folder, {shared}. Put there what it must read."
            self._found.add("folder", name, says, has=False)

    def _web(self) -> None:
        hosts = [found[1] for each in _URL.findall(self._task.prompt) if (found := _HOST.match(each))]
        for host in list(dict.fromkeys(hosts))[:_MOST]:
            public = _is_public(host)
            says = (
                "It opens public pages. It is signed in nowhere."
                if public
                else "This is on your Mac or in your own network, and a Heinzel opens public pages only."
            )
            self._found.add("web", host, says, has=public)
        if "WebFetch" in self._tools and not hosts:
            self._found.add("web", "web pages", "It opens public pages. It is signed in nowhere.", has=True)
        if "WebSearch" in self._tools or _SEARCH.search(self._task.prompt):
            # `JobTurn.searches`: also where a chat can search, a run of a job is offered no search.
            says = "In a job a Heinzel can't search the web. It opens public pages: write their addresses in the task."
            self._found.add("search", "searching the web", says, has=False)

    def _connectors(self) -> None:
        here = {each.place: each for each in places(self._kernel)}
        can = readable(self._kernel)
        for server in list(dict.fromkeys(_server(name) for name in sorted(self._tools) if name.startswith("mcp__"))):
            if (only := next((says for mark, says in _ONLY_CLAUDE.items() if mark in _flat(server)), None)) is not None:
                self._found.add("other", only, "A Heinzel can't do this in a job.", has=False)
            elif (place := next((each for each in here if _flat(each) == f"mcp-{_flat(server)}"), None)) is not None:
                self._place(place, here[place].name)
            elif (data := next((kind for mark, kind in _DATA if mark in _flat(server)), None)) in can and data:
                has = self._found.gives(MayRead(data=data))
                says = "It reads this through hz's own connection." if has else _FULL
                self._found.add("data", _DATA_WORDS[data], says, has=has)
            else:
                says = "This connector is at Claude only. Connect it in hz, under Settings, then look again."
                self._found.add("connector", server[:120], says, has=False)

    def _place(self, place: str, name: str) -> None:
        try:
            [may] = looked_up(self._kernel, Access(may=[MayTools(place=place)]), Access()).may
        except HeinzelError as exc:
            self._found.add("connector", name, f"{exc}.", has=False)
            return
        has = self._found.gives(may)
        says = "It looks things up there by itself. It changes nothing there by itself." if has else _FULL
        self._found.add("connector", name, says, has=has)

    def _told(self) -> None:
        prompt = self._task.prompt
        if self._tools & _NOTICES or _NOTICE.search(prompt):
            self._found.add("notice", "a notice", "It sends one when something needs you.", has=True)
        if _ALERT.search(prompt):
            says = "A job sends a notice, and no alert that stands over all windows."
            self._found.add("alert", "an alert", says, has=False)
        if _MEMORY.search(prompt):
            self._memory()
        known = _LOOKS | _WRITES | _QUIET | _COMMANDS | _NOTICES | {"WebFetch", "WebSearch"}
        for name in sorted(self._tools - known):
            if not name.startswith("mcp__"):
                self._found.add("other", name[:120], "hz doesn't know this tool of Claude.", has=False)

    def _memory(self) -> None:
        """Its last report where that was about pages alone, else a file; one made after a page is closed to a run."""
        there = {each.kind for each in self._found.lines if each.has}
        web = "web" in there
        if there & {"data", "connector"}:
            has, says = False, "The next run hears when the last one was, and nothing of what it read there."
        elif web and self._tools & _COMMANDS:
            has, says = (
                False,
                (
                    "It opens pages and runs commands in one run, and then the next run hears nothing of it. "
                    "Make two jobs of it: one for the pages, one for the commands."
                ),
            )
        elif web:
            has, says = True, "Each run hears what the last one reported, and says what is new."
        elif self._able:
            has, says = True, "It keeps what it must know next time in a file in the shared folder."
        else:
            has, says = False, "It would keep a file for that with commands, and these are off on this Mac."
        self._found.add("memory", "a memory from run to run", says, has=has)


def _named(may: May) -> str:
    """What a yes names once: a kind of data, or a place."""
    return getattr(may, "data", "") or getattr(may, "place", "")


def _program(rule: str) -> str:
    """The program a rule such as `git status:*` allows; empty when it is none."""
    first = rule.replace(":*", " ").split()
    return name if first and re.fullmatch(r"[A-Za-z0-9._+-]{1,60}", name := Path(first[0]).name) else ""


def _is_public(host: str) -> bool:
    """Whether a name can be one in the web; what it leads to is looked at when it is opened."""
    try:
        return is_public(host.strip("[]"))
    except ValueError:  # a name
        return "." in host and not host.casefold().endswith((".local", ".localhost", ".internal", ".lan"))


def _server(tool: str) -> str:
    return tool.removeprefix("mcp__").partition("__")[0]


def _flat(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")


def _folder_of(path: str) -> str:
    """The folder a path in a prompt means: itself, or the one its file is in; empty when it is not there."""
    place = Path(path.rstrip(".:!")).expanduser()
    try:
        return str(place) if place.is_dir() else str(place.parent) if place.is_file() else ""
    except (OSError, ValueError):
        return ""


__all__ = ["Looking", "Needs"]
