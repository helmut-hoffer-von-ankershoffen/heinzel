"""What every head needs to know about the operations it exposes: their path and their public parameters.

The head rules that need no kernel type live in spec and keep this module as their `__module__`: `restricts`,
`command_words`, `input_schema`, the head names, `ServedTool` and `ServedTools` in `heinzel.spec._head_exposure`, the
closed exposure without a login (`Exposure`, `without_login`) in `heinzel.spec._login_exposure`.
`Exposed` stays here because it holds the kernel's `ModuleRecord`, and `exposed` because it computes paths with
`heinzel.kernel._paths` over that record; the plan keeps both in the kernel. `exposed` reads `restricts` here at call
time, so setting it here (a test's `monkeypatch`) still applies.
"""

import inspect
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from heinzel.kernel import _head_view

from heinzel.kernel._kernel import ModuleRecord
from heinzel.kernel._lets import OperationLet
from heinzel.kernel._paths import operation_path, public_parameters
from heinzel.spec._head_exposure import (
    API_PRIVATE,
    MCP_HTTP,
    MCP_STDIO,
    ServedTool,
    ServedTools,
    command_words,
    input_schema,
    restricts,
)
from heinzel.spec._login_exposure import Exposure, without_login

__all__ = [
    "API_PRIVATE",
    "MCP_HTTP",
    "MCP_STDIO",
    "Exposed",
    "Exposure",
    "ServedTool",
    "ServedTools",
    "command_words",
    "exposed",
    "input_schema",
    "restricts",
    "without_login",
]


@dataclass(frozen=True, slots=True)
class Exposed:
    """An operation as a head sees it."""

    record: ModuleRecord
    operation: OperationLet
    path: tuple[str, ...]
    """`("system", "doctor")`: the CLI words, the MCP tool name parts, the REST path segments."""
    parameters: tuple[inspect.Parameter, ...]
    """Parameters a caller supplies; injected ones (services, settings, the kernel) are left out."""
    returns: Any
    """The return annotation, for output schemas."""

    @property
    def name(self) -> str:
        """A flat name for heads without hierarchy: `system_doctor`, `system_config_get`."""
        return "_".join(self.path).replace("-", "_")


def exposed(kernel: "_head_view.HeadKernel", head: str) -> list[Exposed]:
    """Every operation `head` should expose, in module order.

    An operation is left out when it needs a service only a disabled module provides, or when its `heads` restrict it
    to other heads. An operation that shares its module's name takes the module's own path (`owns_path`).
    """
    result: list[Exposed] = []
    for record, operation in kernel.lets(OperationLet):
        if operation.private and head in {"api", MCP_HTTP}:
            continue
        if not kernel.available(operation.func) or restricts(operation.heads, head):
            continue
        signature = operation.signature()
        result.append(
            Exposed(
                record=record,
                operation=operation,
                path=operation_path(kernel, record, operation),
                parameters=public_parameters(kernel, operation),
                returns=signature.return_annotation,
            )
        )
    return result
