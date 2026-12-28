"""What a chat's action card says: what would happen, with which values, and the command that does the same.

All of it is made here, from the declaration of the operation that would run and the arguments it would get: a model
that proposes something writes the values, never the words around them (ADR 0193).
"""

import inspect
import json
import re
import shlex
from collections import Counter
from collections.abc import Collection, Mapping

from pydantic import JsonValue
from pydantic_core import to_jsonable_python

from heinzel import Kernel, OperationLet, clean_text
from heinzel.kernel import FOUND_MODULE, command_words, operation_path, public_parameters
from heinzel.kernel._browser import BROWSER_MODULE
from heinzel.modules.system.runner.chat._action_value import ActionValue
from heinzel.modules.system.runner.chat._letter import ANSWER, Letter, letter_of, rest_of
from heinzel.modules.system.runner.chat._models import ChatAction
from heinzel.services.session._tool_presentation import whole_command
from heinzel.spec._text import display_name
from heinzel.spec._unseen import show_unseen

_BOOKKEEPING = re.compile(r"(?:.*_)?(?:session|request)_id|expected_\w+")
"""Names of what hz's own personal operations pass along to be safe; it says nothing to a person and is in Details."""
_FIRST_THOUGHT = re.compile(r"[;:]\s|\.(?:\s|$)")
_SAYS_TOO_LITTLE = re.compile(r"(?:Show|List|Print)\b|.*(?<![\w-])--?[a-z]", re.DOTALL)
"""Words for the command line: they tell what it prints first, or name a flag, not what a press would do."""


def _known(
    kernel: Kernel | None, module: str, operation: str
) -> tuple[Kernel, OperationLet, tuple[str, ...], tuple[inspect.Parameter, ...]] | None:
    if kernel is None:
        return None
    for record, let in kernel.lets(OperationLet):
        if record.qualname == module and let.name == operation:
            return kernel, let, operation_path(kernel, record, let), public_parameters(kernel, let)
    return None


def describe(kernel: Kernel | None, module: str, operation: str, arguments: dict[str, JsonValue]) -> str:
    """An action as the command that does the same, built from what runs: `hz system config set org.role lead`.

    What the command line does not have, or not with these arguments, shows its name and each argument.
    """
    if found := _known(kernel, module, operation):
        _kernel, let, path, parameters = found
        if (let.heads is None or "cli" in let.heads) and set(arguments) <= {each.name for each in parameters}:
            return show_unseen(whole_command(command_words(path), parameters, arguments))
    words = [f"{module}.{operation}"]
    for name, value in arguments.items():
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        words.append(f"{name}={shlex.quote(text)}")
    return show_unseen(" ".join(words))


def _wish(summary: str, path: tuple[str, ...]) -> tuple[str, str]:
    """An operation's own words as what somebody wants to do, "file a work item in your tracker", and the rest of them.

    Nothing is dropped: that a run costs money may well stand behind the semicolon. Words that only describe the command
    line get a sentence of hz's own, and stand below it as what they are.
    """
    said = summary.replace("`", "").strip()
    if _SAYS_TOO_LITTLE.match(said):
        return f"run “hz {' '.join(path)}”", f"This changes something. The command says about itself: {said}"
    first, *rest = _FIRST_THOUGHT.split(said, maxsplit=1)
    more = "".join(rest).strip()
    wish = first if first[1:2].isupper() else first[:1].lower() + first[1:]
    return wish.strip(), more[:1].upper() + more[1:]


def _name(parameter: str) -> str:
    words = " ".join(show_unseen(parameter).replace("_", " ").replace("-", " ").split())
    return words[:1].upper() + words[1:]


def _text(value: JsonValue) -> str:
    """A value as people read it, in full: a list one per line, yes or no for a switch, what nobody sees written out."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, str) and (value.strip() or not value):
        return show_unseen(value)
    if isinstance(value, list) and all(_is_a_line(each) for each in value):
        return "\n".join(_text(each) for each in value)
    return show_unseen(json.dumps(value, ensure_ascii=False, indent=2))


def _is_a_line(value: JsonValue) -> bool:
    """Whether a list may show `value` as a line of its own without a doubt where it begins and ends."""
    return (isinstance(value, str) and bool(value.strip()) and "\n" not in value) or isinstance(value, (int, float))


def _row(name: str, value: JsonValue) -> ActionValue:
    """One value under its name, a list with how many it has; where there is none, hz's own word, marked as such."""
    if value is None:
        return ActionValue(name=name, value="nothing", own=True)
    if value in ("", [], {}):
        return ActionValue(name=name, value="empty", own=True)
    entries = len(value) if isinstance(value, list) else 1
    return ActionValue(name=f"{name} ({entries})" if entries > 1 else name, value=_text(value))


def _values(
    arguments: Mapping[str, JsonValue],
    parameters: tuple[inspect.Parameter, ...] = (),
    guessed: Collection[str] = (),
) -> list[ActionValue]:
    """Every value it would run with, and a default the proposal leaves to the operation.

    An empty value is among them where it does something: where one has to be, or where it takes away what the operation
    would do by itself. One that is the operation's own default only names a field nobody filled in. One in `guessed`
    is marked: nobody said it.
    """
    defaults: dict[str, JsonValue] = to_jsonable_python(
        {each.name: each.default for each in parameters if each.default is not inspect.Parameter.empty}, fallback=str
    )
    idle = {name: default for name, default in defaults.items() if default in (None, "", [], {})}
    left = {name: default for name, default in defaults.items() if name not in idle}
    order = [each.name for each in parameters if each.name in arguments or each.name in left]
    given = {name: arguments.get(name, left.get(name)) for name in dict.fromkeys([*order, *arguments])}
    held = {name: value for name, value in given.items() if name not in idle or value != idle[name]}
    names = Counter(map(_name, held))
    # Two arguments may read alike (`to`, `To`): then each goes by its exact name, so that both are told apart.
    rows = [(name, _row(_name(name) if names[_name(name)] == 1 else show_unseen(name), held[name])) for name in held]
    return [row.model_copy(update={"guessed": True}) if name in guessed and not row.own else row for name, row in rows]


def spoken(kernel: Kernel | None, action: ChatAction) -> tuple[str, str, list[ActionValue]]:
    """What `action` would do in plain words, what else is to say about it, and every value it would do it with.

    The words are empty for an operation hz no longer knows: the card then shows the command.
    """
    guessed: list[str] = getattr(action, "guessed", [])  # an hz that updated itself may hold one without (ADR 0180)
    if action.module.startswith(FOUND_MODULE):
        # As people read them, `reserve_book` of `town-library`; Details has both exactly.
        tool = " ".join(clean_text(action.operation).replace("_", " ").replace("-", " ").split())
        server = display_name(" ".join(clean_text(_server(action)).split()))
        return f"use “{tool}” of the connected server “{server}”", "", _values(action.arguments, guessed=guessed)
    if action.module == BROWSER_MODULE:
        # Its other arguments are a ref and a fingerprint, which tell a person nothing; hz's own gate wrote the
        # sentence. It quotes how a typed text starts: all of it is what they say yes to.
        typed = {name: value for name, value in action.arguments.items() if name == "text"}
        return "do this on a web page", "", [_row("What", action.command), *_values(typed, guessed=guessed)]
    found = _known(kernel, action.module, action.operation)
    if found is None:
        return "", "", _values(action.arguments, guessed=guessed)
    _kernel, let, path, parameters = found
    arguments = action.arguments
    if action.module == "heinzel":
        parameters = tuple(each for each in parameters if not _BOOKKEEPING.fullmatch(each.name))
        arguments = {name: value for name, value in arguments.items() if not _BOOKKEEPING.fullmatch(name)}
    if (action.module, action.operation) == ANSWER:
        return "send this answer to a mail", "", _values(arguments, parameters, guessed)
    return *_wish(let.summary, path), _values(arguments, parameters, guessed)


def letter(action: ChatAction) -> Letter | None:
    """The text it would send, as it goes out; None when it sends none."""
    return letter_of(action, _values(rest_of(action)))


def _server(action: ChatAction) -> str:
    """The server's name as the tool list has it, `mcp__<name>__<tool>`; its id when the name says nothing."""
    named = action.tool.removeprefix("mcp__").removesuffix(f"__{action.operation}")
    return named or action.module.removeprefix(FOUND_MODULE)
