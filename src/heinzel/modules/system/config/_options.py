"""The known values of settings, looked up when Settings shows them (hlhg).

A module offers them with `module.options("team.layer")`; the config report writes what it finds into the setting's
schema as `x-options: {source: "values", values, labels, free}`, which every web app since z348 renders as a choice.
A setting declares `x-options: {source: "provider"}` where its values come from such a lookup: until one answers, an
app reads that as text. A lookup that fails, finds nothing or is not done within the budget changes nothing, so it
never blocks or breaks the report.
"""

import contextvars
import inspect
import logging
import threading
from collections.abc import Callable, Iterable, Mapping
from typing import Any, cast

from heinzel import Kernel, OptionsLet, Settings
from heinzel.kernel import CapabilityView
from heinzel.kernel._logging import log_event

logger = logging.getLogger(__name__)

BUDGET_SECONDS = 2.0
"""How long the report waits for every lookup together; what is not done by then is left out."""
LOOKUP = "provider"
"""The `x-options` source of a setting whose values a lookup gives; an app that gets no values shows text."""

Options = tuple[list[str], dict[str, str]]


def _normalized(found: Iterable[str] | Mapping[str, str]) -> Options:
    """Values in order, each once, and their labels."""
    if isinstance(found, Mapping):
        labels = {str(value): str(label) for value, label in cast("Mapping[object, object]", found).items()}
        return list(labels), {value: label for value, label in labels.items() if label != value}
    return list(dict.fromkeys(str(value) for value in found)), {}


def _needs_service(provider: Callable[..., object]) -> bool:
    """Whether a lookup takes anything but the kernel, its settings and what is installed."""
    parameters = inspect.signature(provider, eval_str=True).parameters.values()
    return any(parameter.annotation not in (Kernel, Settings, CapabilityView) for parameter in parameters)


def lookup(kernel: Kernel, budget: float = BUDGET_SECONDS) -> dict[str, Options]:
    """The values every `OptionsLet` offers, by setting, from the lookups done within `budget` seconds."""
    # Lookups that need no service go first: a slow service must not use up the budget of what is already in memory.
    lets = sorted((let for _, let in kernel.lets(OptionsLet)), key=lambda let: _needs_service(let.provider))
    if not lets:
        return {}
    found: dict[str, Options] = {}
    lock = threading.Lock()

    def run() -> None:
        for let in lets:
            try:
                values, labels = _normalized(kernel.call(let.provider))
            except Exception as exc:  # noqa: BLE001 - a module's lookup never breaks Settings
                log_event(
                    logger, "config.options.failed", level=logging.WARNING, setting=let.name, error=type(exc).__name__
                )
                continue
            if values:
                with lock:
                    found.setdefault(let.name, (values, labels))

    # One thread, so lookups never resolve services at the same time; it carries the caller's context (who asks).
    worker = threading.Thread(
        target=contextvars.copy_context().run, args=(run,), name="hz-setting-options", daemon=True
    )
    worker.start()
    worker.join(budget)
    if worker.is_alive():
        log_event(logger, "config.options.slow", level=logging.WARNING, budget=budget)
    with lock:
        return dict(found)


def _table(value: object) -> dict[str, Any] | None:
    """`value` when it is a JSON object, else None."""
    return cast("dict[str, Any]", value) if isinstance(value, dict) else None


def _node(schema: dict[str, Any], path: list[str]) -> dict[str, Any] | None:
    """The schema of a nested property (`beads.label`) or a table column (`releases.ref`), or None."""
    node: dict[str, Any] | None = schema
    for part in path:
        if node is None:
            return None
        variants = cast("list[object]", node.get("anyOf") or [])
        branches = [node, *(t for t in map(_table, variants) if t is not None)]
        found: dict[str, Any] | None = None
        for branch in branches:
            items = _table(branch.get("items")) or {}
            for properties in (_table(branch.get("properties")), _table(items.get("properties"))):
                if found is None and properties is not None:
                    found = _table(properties.get(part))
        node = found
    return node


def apply(schemas: Mapping[str, dict[str, Any] | None], found: Mapping[str, Options]) -> None:
    """Write `found` into the schema of each setting, by `section.key` (and a nested path below it), in place.

    A setting that lists installed adapters or modules keeps its own source.
    """
    for name, (values, labels) in found.items():
        key = max((k for k in schemas if name == k or name.startswith(f"{k}.")), key=len, default=None)
        root = schemas.get(key) if key else None
        if root is None or key is None:
            continue
        node = _node(root, name.removeprefix(key).strip(".").split(".")) if name != key else root
        if node is None:
            continue
        declared = cast("dict[str, Any]", node.get("x-options") or {})
        if declared.get("source") not in {None, LOOKUP, "values"}:
            continue
        node["x-options"] = {
            **declared,
            "source": "values",
            "values": values,
            "labels": labels,
            "free": declared.get("free", True),
        }
