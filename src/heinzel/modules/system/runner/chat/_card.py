"""What a chat's action card says: the command that does the same."""

import json
import shlex

from pydantic import JsonValue

from heinzel import Kernel, OperationLet
from heinzel.kernel import command_words, operation_path, public_parameters
from heinzel.services.session._tool_presentation import whole_command


def describe(kernel: Kernel | None, module: str, operation: str, arguments: dict[str, JsonValue]) -> str:
    """An action as the command that does the same, built from what runs: `hz system config set org.role lead`.

    What the command line does not have, or not with these arguments, shows its name and each argument.
    """
    found = [] if kernel is None else [(kernel, *one) for one in kernel.lets(OperationLet)]
    for known, record, let in found:
        if record.qualname != module or let.name != operation or not (let.heads is None or "cli" in let.heads):
            continue
        parameters = public_parameters(known, let)
        if set(arguments) <= {parameter.name for parameter in parameters}:
            return whole_command(command_words(operation_path(known, record, let)), parameters, arguments)
    words = [f"{module}.{operation}"]
    for name, value in arguments.items():
        if value is not None:
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            words.append(f"{name}={shlex.quote(text)}")
    return " ".join(words)
