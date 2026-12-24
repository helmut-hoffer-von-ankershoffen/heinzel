"""The kinds of a person's data a Heinzel may ask for, and what a turn needs to know about its rights (ADR 0193).

An operation names its kind with `@module.operation(data="work-items")`. The kind says what the person is asked about;
it opens nothing by itself, and it changes nothing for the command line, MCP or any other agent. What a turn may read
is decided at every call, from the person's own presses (`heinzel.modules.heinzel._data_rights`).

Read through the functions here, not from the operation itself: a process that updated itself in place may still hold
an operation of a class from before the fields.
"""

from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Final, Literal, Protocol, cast, get_args

DataKind = Literal["work-items", "mail", "calendar", "documents"]
"""A kind of the person's data, as one question asks about it."""
DATA_KINDS: Final[tuple[DataKind, ...]] = get_args(DataKind)
KIND_OF_CAPABILITY: Final[Mapping[str, DataKind]] = MappingProxyType(
    {"tracker": "work-items", "mail": "mail", "calendar": "calendar", "documents": "documents"}
)
"""What an operation that asks for a capability reads: it can't call the person's mail their work items."""


class _Requirement(Protocol):
    @property
    def capability(self) -> str: ...


class DataRights(Protocol):
    """What one turn of the owner's Heinzel may read, asked at every call; built for that turn only."""

    def refusal(self, kind: DataKind) -> str | None:
        """None when the Heinzel may read `kind` now; else what it is told, after the person was asked if one is there.

        Says nothing about the data: hz has not looked.
        """
        ...

    def holds(self, kind: DataKind) -> bool:
        """Whether the right to read `kind` still holds; asked again before a result is handed over."""
        ...

    def note_read(self, kind: DataKind) -> None:
        """Remember that the turn has read `kind`."""
        ...

    def keeps_in(self) -> bool:
        """Whether nothing may leave hz any more: nobody watches this turn, and it has read the person's data."""
        ...


def data_of(operation: object) -> DataKind | None:
    """The kind of the person's data `operation` reads or changes; None when it names none."""
    return cast("DataKind | None", getattr(operation, "data", None))


def contained(operation: object) -> bool:
    """Whether `operation` says that no text of its arguments leaves hz; one that says nothing counts as sending."""
    return getattr(operation, "contained", False) is True


def data_problem(name: str, data: str | None, requires: Iterable[_Requirement]) -> str | None:
    """Why the operation `name` can't have the kind `data`, or None when it can."""
    if data is None:
        return None
    if data not in DATA_KINDS:
        return f"Operation {name!r} has data={data!r}; use one of {', '.join(DATA_KINDS)}"
    for requirement in requires:
        own = KIND_OF_CAPABILITY.get(requirement.capability)
        if own is not None and own != data:
            return (
                f"Operation {name!r} can't call its data {data!r}: it requires {requirement.capability}, and the "
                f"person is asked about that as {own!r}"
            )
    return None


__all__ = [
    "DATA_KINDS",
    "KIND_OF_CAPABILITY",
    "DataKind",
    "DataRights",
    "contained",
    "data_of",
    "data_problem",
]
