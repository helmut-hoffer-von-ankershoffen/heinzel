"""What a chat's action card says: what would happen, with which values, and the command that does the same.

All of it is made here, from the declaration of the operation that would run and the arguments it would get: a model
that proposes something writes the values, never the words around them (ADR 0193).
"""

import inspect
import json
import re
import shlex
from collections.abc import Mapping
from typing import Annotated, Final, cast, get_args, get_origin

from pydantic import JsonValue
from pydantic.fields import FieldInfo

from heinzel import Kernel, OperationLet, clean_text
from heinzel.kernel import FOUND_MODULE, command_words, operation_path, public_parameters
from heinzel.kernel._browser import BROWSER_MODULE
from heinzel.modules.system.runner.chat._models import ActionValue, ChatAction
from heinzel.services.session._tool_presentation import whole_command

LEFT_OUT: Final = "x-left-out"
"""In a parameter's `json_schema_extra`: what happens when it is left out, for the card to say it."""
_BOOKKEEPING = re.compile(r"(?:.*_)?(?:session|request)_id|expected_\w+")
"""Names of what hz's own personal operations pass along to be safe; it says nothing to a person and is in Details."""
_FIRST_THOUGHT = re.compile(r"[;:]\s|\.(?:\s|$)")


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
            return whole_command(command_words(path), parameters, arguments)
    words = [f"{module}.{operation}"]
    for name, value in arguments.items():
        if value is not None:
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            words.append(f"{name}={shlex.quote(text)}")
    return " ".join(words)


def _wish(summary: str) -> tuple[str, str]:
    """An operation's own words as what somebody wants to do, "file a work item in your tracker", and the rest of them.

    Nothing is dropped: that a run costs money may well stand behind the semicolon.
    """
    first, *rest = _FIRST_THOUGHT.split(summary.replace("`", "").strip(), maxsplit=1)
    more = "".join(rest).strip()
    wish = first if first[1:2].isupper() else first[:1].lower() + first[1:]
    return wish.strip(), more[:1].upper() + more[1:]


def _name(parameter: str) -> str:
    words = " ".join(clean_text(parameter).replace("_", " ").replace("-", " ").split())
    return words[:1].upper() + words[1:]


def _text(value: JsonValue) -> str:
    """A value as people read it, in full: a list one per line, yes and no for a switch."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, list) and not any(isinstance(each, (list, dict)) for each in value):
        return "\n".join(_text(each) for each in value)
    return json.dumps(value, ensure_ascii=False, indent=2)


def _left_out(annotation: object) -> str | None:
    for extra in get_args(annotation)[1:] if get_origin(annotation) is Annotated else ():
        more: object = cast("object", extra.json_schema_extra) if isinstance(extra, FieldInfo) else None
        if isinstance(more, dict):
            said = cast("dict[str, object]", more).get(LEFT_OUT)
            return said if isinstance(said, str) else None
    return None


def _values(parameters: tuple[inspect.Parameter, ...], arguments: Mapping[str, JsonValue]) -> list[ActionValue]:
    """Every value it would run with, also one nobody named but that decides what happens."""
    shown: list[ActionValue] = []
    for parameter in parameters:
        value = arguments.get(parameter.name, parameter.default)
        if value is inspect.Parameter.empty or value is None or value in ("", []):
            if (said := _left_out(parameter.annotation)) is not None:
                shown.append(ActionValue(name=_name(parameter.name), value=said))
        else:
            shown.append(ActionValue(name=_name(parameter.name), value=_text(value)))
    known = {parameter.name for parameter in parameters}
    return shown + _plain({name: value for name, value in arguments.items() if name not in known})


def _plain(arguments: Mapping[str, JsonValue]) -> list[ActionValue]:
    return [ActionValue(name=_name(name), value=_text(value)) for name, value in arguments.items() if value is not None]


def spoken(kernel: Kernel | None, action: ChatAction) -> tuple[str, str, list[ActionValue]]:
    """What `action` would do in plain words, what else is to say about it, and every value it would do it with.

    The words are empty for an operation hz no longer knows: the card then shows the command.
    """
    if action.module.startswith(FOUND_MODULE):
        tool, server = (" ".join(clean_text(each).split()) for each in (action.operation, _server(action)))
        return f"use “{tool}” of the connected server “{server}”", "", _plain(action.arguments)
    if action.module == BROWSER_MODULE:
        # Its arguments are a ref and a fingerprint, which tell a person nothing; hz's own gate wrote the sentence.
        return "do this on a web page", "", [ActionValue(name="What", value=clean_text(action.command))]
    found = _known(kernel, action.module, action.operation)
    if found is None:
        return "", "", _plain(action.arguments)
    _kernel, let, _path, parameters = found
    values = _values(parameters, action.arguments)
    if action.module == "heinzel":
        kept = {_name(each.name) for each in parameters if _BOOKKEEPING.fullmatch(each.name)}
        values = [value for value in values if value.name not in kept]
    return *_wish(let.summary), values


def _server(action: ChatAction) -> str:
    """The server's name as the tool list has it, `mcp__<name>__<tool>`; its id when the name says nothing."""
    named = action.tool.removeprefix("mcp__").removesuffix(f"__{action.operation}")
    return named or action.module.removeprefix(FOUND_MODULE)
