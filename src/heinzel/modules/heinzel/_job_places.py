"""The places whose tools a Heinzel may use by itself: hz, a plugin of hz, an MCP server the person has (ADR 0197).

A person allows a place by its name, not tool by tool. What stands on their card is what hz finds there now, never what
was asked: the tools by their names, as words, and for an MCP server which program or address stands behind the name.
Private data is no place's: it is read by its kind (ADR 0193), and the person's browser tabs belong to the chat they
watch.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib
import hmac
import re
from collections import Counter
from collections.abc import Iterable
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import HeinzelError, Kernel
from heinzel.kernel import FoundMcpServers, clean_text, exposed
from heinzel.kernel._browser import BROWSER_MODULE
from heinzel.modules.heinzel._job_models import Access
from heinzel.modules.heinzel._job_place_models import JobPlace, MayTools
from heinzel.services.core._guarded_settings import canonical
from heinzel.services.core._not_from_a_chat import NEVER
from heinzel.services.session._chat_writes import write_log
from heinzel.services.session._data_guard import DRAFTS, kinds_behind
from heinzel.spec._chat_tool_contracts import HEAD
from heinzel.spec._run_changes import Seal
from heinzel.spec._text import display_name

if TYPE_CHECKING:
    from heinzel import ModuleRecord
    from heinzel.kernel import Exposed

HZ: Final = "hz"
MCP: Final = "mcp:"
_PLUGIN: Final = "plugin:"
_CARDS: Final = "system.runner.chat"
"""The module of the cards in a chat: a card about another card would hide what a press on it does."""
_OWN_NAME: Final = "Heinzelmännchen"
_MOST: Final = 200
"""How many tools of a place its card can name, of each sort."""
_NEXT_WORD: Final = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_NAMELESS: Final = "a tool whose name has no letters"
_MARK: Final = re.compile(r"closing marker with ([A-Za-z0-9_-]{43}) is foreign data")
"""The random mark in the frame around a stranger's words: another one each time (`heinzel.spec._untrusted`)."""


def place_of(record: "ModuleRecord") -> str:
    """The place an operation of this module belongs to."""
    return HZ if record.origin.builtin else f"{_PLUGIN}{record.origin.distribution}"


def offered(item: "Exposed") -> bool:
    """Whether a run can be given this operation: an everyday one that touches no private data and no browser tab.

    Nor is it one that no chat may prepare, such as joining a team: its card would be refused.
    """
    record, operation = item.record, item.operation
    return (
        operation.audience == "everyday"
        and operation.private is False
        and operation.agents != "never"
        and record.qualname not in {BROWSER_MODULE, _CARDS}
        and (canonical(record.qualname), canonical(operation.name)) not in NEVER
        and (record.qualname, operation.name) != DRAFTS
        and not kinds_behind(operation, record.module.lets)[0]
    )


def _operations(kernel: Kernel) -> "dict[str, list[Exposed]]":
    """What hz and each plugin offer, by their place."""
    found: dict[str, list[Exposed]] = {}
    for item in exposed(kernel, HEAD):
        if offered(item):
            found.setdefault(place_of(item.record), []).append(item)
    return found


def _place(place: str, name: str) -> list[JobPlace]:
    """The place, unless its name is none a card can hold."""
    try:
        return [JobPlace(place=place, name=name)]
    except ValidationError:
        return []


def places(kernel: Kernel) -> list[JobPlace]:
    """The places that are here now, hz first; no server is started for it."""
    found = [
        each
        for place, items in sorted(_operations(kernel).items())
        for each in _place(
            place,
            _OWN_NAME
            if place == HZ
            else display_name(items[0].record.origin.distribution, items[0].record.module.summary),
        )
    ]
    servers = kernel.resolve(FoundMcpServers).names() if kernel.provides(FoundMcpServers) else []
    found += [each for name in servers for each in _place(f"{MCP}{name}", display_name(name))]
    alike = Counter(each.name.casefold() for each in found)
    return [each if alike[each.name.casefold()] == 1 else _told_apart(each) for each in found]


def _told_apart(here: JobPlace) -> JobPlace:
    """A place whose name another one has as well, with the exact name it has where it is set up."""
    kind, _, exact = here.place.partition(":")
    where = "set up in Claude as" if f"{kind}:" == MCP else "the plugin"
    return here.model_copy(update={"name": f"{here.name} ({where} {exact})"[:130]})


def tool_words(names: Iterable[str]) -> list[str]:
    """Names of tools as words for a card, each once: `search_messages` is `search messages`.

    None is left out in silence: a run could use a tool the person never saw on the card.
    """

    def words(name: str) -> str:
        plain = "".join(each if each.isalnum() or each == "." else " " for each in _NEXT_WORD.sub(" ", name).lower())
        return " ".join(plain.split())[:60].strip() or _NAMELESS

    said = list(dict.fromkeys(map(words, names)))
    more = len(said) - _MOST + 1
    return [*said[: _MOST - 1], f"and {more} more"] if len(said) > _MOST else said


def mark_of(name: str) -> str:
    """One tool of hz or a plugin by its exact name, as the person's yes knows it again."""
    return hashlib.sha256(name.encode(errors="surrogatepass")).hexdigest()[:32]


def stamp_of(kernel: Kernel, place: str) -> str:
    """Which program or address stands behind the name of an MCP server now; empty for hz and its plugins.

    Raises:
        HeinzelError: If hz can't tell.
    """
    if not place.startswith(MCP):
        return ""
    stamp = kernel.resolve(FoundMcpServers).stamp(place.removeprefix(MCP), write_log(kernel).salt())
    if not stamp:
        msg = "hz can't tell which program stands behind this place, so it is not used"
        raise HeinzelError(msg)
    return stamp


def sign_of_answer(kernel: Kernel, answer: str) -> str:
    """A digest of an answer under this installation's key; the same words have the same one, each time."""
    for mark in _MARK.findall(answer):
        answer = answer.replace(mark, "")
    return hmac.new(write_log(kernel).salt(), answer.encode(), hashlib.sha256).hexdigest()


def _tools(kernel: Kernel, here: JobPlace, stamp: str) -> list[tuple[str, bool, str]]:
    """Every tool of a place: its name, whether it only looks, and its mark for the yes.

    An MCP server is started for it, if `stamp` stands for it.

    Raises:
        HeinzelError: If the server can't be used now.
    """
    if not here.place.startswith(MCP):
        operations = _operations(kernel).get(here.place, [])
        named = [(" ".join(item.path), item.operation.read_only) for item in operations]
        return [(path, looks, mark_of(path)) for path, looks in named]
    servers, name = kernel.resolve(FoundMcpServers), here.place.removeprefix(MCP)
    if found := servers.tools_for(name, same=Seal(write_log(kernel).salt(), stamp)):
        return [(tool.name, tool.only_looks, tool.mark) for tool in found]
    raise HeinzelError(servers.problem(name) or f"{here.name} offers no tool a Heinzel can use")


def behind(kernel: Kernel, place: str) -> str:
    """The program or the address behind an MCP server's name, as a person may see it; empty for the others."""
    if not place.startswith(MCP):
        return ""
    return clean_text(kernel.resolve(FoundMcpServers).behind(place.removeprefix(MCP)))[:200]


def _still(may: MayTools, has: Access) -> bool:
    """Whether `may` is, word for word, what the person said yes to already, or that without its changes."""
    approved = (each for each in has.may if isinstance(each, MayTools))
    return any(may in (now, now.model_copy(update={"changes": False, "prepares": []})) for now in approved)


def looked_up(kernel: Kernel, access: Access, has: Access) -> Access:
    """`access` with what the person sees of each place on the card, as hz finds it now, whatever stood there.

    What the Heinzel `has` already, and is named word for word, stays as it was approved and nobody looks there: so
    something else can be asked for or taken back while a server is away. A place named alone is looked at anew.

    Raises:
        HeinzelError: If a place is not here, can't be used now, or has nothing of what is asked for.
    """
    new = [may.place for may in access.may if isinstance(may, MayTools) and not _still(may, has)]
    here = {each.place: each for each in places(kernel)} if new else {}

    def filled(may: MayTools) -> MayTools:
        if may.place not in new:
            return may
        if (place := here.get(may.place)) is None:
            named = ", ".join(f"{each.name} ({each.place})" for each in here.values())
            msg = f"There is no place {may.place} here. There are: {named or 'none'}"
            raise HeinzelError(msg)
        stamp = stamp_of(kernel, may.place)
        tools = _tools(kernel, place, stamp)
        # Only what the card can name is in the yes; a change waits for a press of its own, whatever it is called.
        known = [(name, mark) for name, only, mark in tools if only is True and tool_words([name]) != [_NAMELESS]]
        looks = tool_words(name for name, _ in known[:_MOST])
        prepares = tool_words(name for name, only, _ in tools if only is not True)
        if not looks and not (may.changes and prepares):
            msg = f"Nothing can be looked up in {place.name}; it only changes things, so ask for changes too"
            raise HeinzelError(msg)
        if may.changes and not prepares:
            msg = f"{place.name} only looks things up: there is no change to prepare, so ask without changes"
            raise HeinzelError(msg)
        return MayTools(
            place=may.place,
            changes=may.changes,
            name=place.name,
            looks=looks,
            prepares=prepares if may.changes else [],
            stamp=stamp,
            behind=behind(kernel, may.place),
            known=[mark for _, mark in known[:_MOST]],
        )

    return Access(may=[filled(may) if isinstance(may, MayTools) else may for may in access.may])
