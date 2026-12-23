"""The number on a sidebar entry: how many things wait behind it, counted from what the plugin keeps (ADR 0072)."""

__lazy_modules__ = ["heinzel.modules.system.ui._models", "heinzel.modules.system.ui._shapes"]

from collections.abc import Callable, Iterable
from typing import Any

from heinzel import ModuleRecord, NavLet, OperationLet
from heinzel.modules.system.ui._models import Waiting
from heinzel.modules.system.ui._shapes import count_shape

_View = Callable[[Any], Any]


def counting(let: NavLet) -> tuple[str | None, _View | None]:
    """What counts the things waiting behind an entry; none for a NavLet a plugin made before there were numbers."""
    return getattr(let, "source", None), getattr(let, "waiting", None)


def asks_a_service(operation: OperationLet, name: str) -> str | None:
    """Why a source can't count: it runs every minute for as long as the app is open, so it may need no capability."""
    if not operation.requires:
        return None
    needs = ", ".join(str(requirement) for requirement in operation.requires)
    return f"its source `{name}` requires {needs}; a waiting number is counted from what the plugin keeps"


def numbers(
    entries: Iterable[tuple[ModuleRecord, NavLet]],
    uncounted: Callable[[ModuleRecord, str], str | None],
    viewed: Callable[[ModuleRecord, str, str, _View, _View], tuple[Any, str | None]],
) -> list[Waiting]:
    """The number of each entry that declares one, each isolated, in the sidebar's order."""
    found: list[tuple[int, Waiting]] = []
    for record, let in entries:
        source, count = counting(let)
        if source is None or count is None:
            continue
        item = f"{record.qualname}:{let.name}"
        why = uncounted(record, source)
        value, problem = (None, f"{item}: {why}") if why else viewed(record, item, source, count, count_shape)
        found.append((let.order, Waiting(id=item, count=value, problem=problem)))
    return [entry for _, entry in sorted(found, key=lambda pair: (pair[0], pair[1].id))]
