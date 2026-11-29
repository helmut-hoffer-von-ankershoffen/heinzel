"""Late access to provider validation bindings at their historical patch points."""

import sys
from typing import TYPE_CHECKING, Protocol, cast

if TYPE_CHECKING:
    import re
    from collections.abc import Callable, Iterable


class ProviderBindings(Protocol):
    """Mutable validation settings supplied by the historical provider facade."""

    MAX_TITLE: int
    MAX_DESCRIPTION: int
    MAX_MAIL_TEXT: int
    MAIL_HEADERS: frozenset[str]

    def plain_addresses(self, values: "Iterable[str]", what: str = "Addresses") -> list[str]:
        """Validate and normalize recipient addresses."""
        ...


class ProviderValidation:
    """Public accessors for historical private validation patch points."""

    def one_line(self, value: str | None, what: str, limit: int) -> str | None:
        """Apply the currently installed single-line validator."""
        validate = cast("Callable[[str | None, str, int], str | None]", self._historical("_one_line"))
        return validate(value, what, limit)

    def bounded(self, value: str | None, what: str, limit: int) -> str | None:
        """Apply the currently installed text length validator."""
        validate = cast("Callable[[str | None, str, int], str | None]", self._historical("_bounded"))
        return validate(value, what, limit)

    @property
    def query_term(self) -> "re.Pattern[str]":
        """The currently installed mail query grammar."""
        return cast("re.Pattern[str]", self._historical("_QUERY_TERM"))

    @property
    def query_keys(self) -> tuple[str, ...]:
        """The currently supported mail query keys."""
        return cast("tuple[str, ...]", self._historical("_QUERY_KEYS"))

    @staticmethod
    def _historical(name: str) -> object:
        # Read on every access: wheel replacement and monkeypatches can replace the facade.
        return vars(sys.modules["heinzel.kernel._protocols"])[name]


def provider_bindings() -> ProviderBindings:
    """Return the current provider settings without importing the facade during declaration."""
    return cast("ProviderBindings", sys.modules["heinzel.kernel._protocols"])
