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

DataKind = Literal["work-items", "mail", "calendar", "documents", "messages"]
"""A kind of the person's data, as one question asks about it. `messages` is what people write in chats such as Slack;
no capability maps to it, so an operation says it by name."""
DATA_KINDS: Final[tuple[DataKind, ...]] = get_args(DataKind)
DataRead = DataKind | Literal["drafts", "heard", "place"]
"""What lets a turn's answer repeat such data: it read a kind or a draft made from it, it heard such an answer, or a
connector of the person's Claude account answered (ADR 0216)."""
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

    def note_read(self, what: DataRead) -> None:
        """Remember what lets the turn's answer repeat the person's data."""
        ...

    def keeps_in(self) -> bool:
        """Whether nothing may leave hz any more: nobody watches this turn, and it or its history read such data."""
        ...

    def note_kept_in(self) -> None:
        """Remember for the person that the turn went without a tool for that reason."""
        ...


def data_of(operation: object) -> DataKind | None:
    """The kind of the person's data `operation` reads or changes; None when it names none."""
    return cast("DataKind | None", getattr(operation, "data", None))


def kinds_of(operation: object, requires: Iterable[_Requirement]) -> tuple[DataKind, ...]:
    """The kinds the person is asked about before their Heinzel runs `operation`: its own, else those of `requires`.

    An operation can't get around the question by naming no kind: what it needs from hz says what it touches.
    """
    if (named := data_of(operation)) is not None:
        return (named,)
    needed = {requirement.capability for requirement in requires}
    return tuple(kind for capability, kind in KIND_OF_CAPABILITY.items() if capability in needed)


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
                f"Operation {name!r} can't call its data {data!r}: it or its module requires "
                f"{requirement.capability}, and the person is asked about that as {own!r}"
            )
    return None


__all__ = [
    "DATA_KINDS",
    "KIND_OF_CAPABILITY",
    "DataKind",
    "DataRead",
    "DataRights",
    "contained",
    "data_of",
    "data_problem",
    "kinds_of",
]
