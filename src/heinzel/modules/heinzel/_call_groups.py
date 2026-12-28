"""Which calls of one answer run beside which: looks beside looks, helpers beside helpers, anything else alone.

Two looks that need the same yes of the person make one card, for `TurnDataRights` lets one in at a time. A helper may
do what counts at once, a bookmark or a theme: so whatever is named behind one waits for it. The tools of the browser
look at one tab, and to scroll it changes what the next one sees. A tool hz knows nothing about runs alone.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._direct_tools",
]

from collections.abc import Mapping
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._direct_tools import EXTERNAL, HELPER, OWN_READS
from heinzel.modules.heinzel._side_by_side import ALONE, HELPERS, LOOKS, Group
from heinzel.modules.heinzel._tool_words import DETAILS
from heinzel.modules.heinzel._web_tools import WEB

if TYPE_CHECKING:
    from heinzel.modules.heinzel._direct_tools import TurnToolbox

_LOOKS: Final = WEB | {"job_list", DETAILS}
"""The tools a turn has beside hz's operations that change nothing and ask nobody."""
_ONE_TAB: Final = "mcp__hz__ui_browser_"


def group_of(toolbox: "TurnToolbox | None", tool: str, arguments: Mapping[str, object]) -> Group:
    """The group of a call, or how to find out."""
    if tool == HELPER:
        return HELPERS
    if tool == "use_tool":
        return _looks(arguments.get("name") in OWN_READS)
    if tool in _LOOKS or toolbox is None:
        return _looks(tool in _LOOKS)
    if tool == f"{EXTERNAL}call":
        return lambda: _looks(_only_reads(toolbox, arguments.get("server"), arguments.get("name")))
    if tool.startswith(EXTERNAL):
        return LOOKS
    return _looks(tool in toolbox.reads() and not tool.startswith(_ONE_TAB))


def _looks(only: bool) -> str:
    return LOOKS if only else ALONE


def _only_reads(toolbox: "TurnToolbox", server: object, name: object) -> bool:
    """Whether a server says that this tool only looks, from what hz knows of it without asking."""
    known = toolbox.external.every() if toolbox.external is not None else []
    return any(tool.name == name and tool.found.namespace == server and tool.read_only for tool in known)
