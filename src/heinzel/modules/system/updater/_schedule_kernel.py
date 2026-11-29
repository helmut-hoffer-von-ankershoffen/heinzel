"""Structural operation and configuration access for the automatic update schedule."""

from collections.abc import Callable
from typing import Any, Protocol

from heinzel.kernel import Config, ModuleRecord, OperationLet, Settings


class UpdateKernel(Protocol):
    """Schedule access using public types also exported by resident older kernels."""

    def provides(self, kind: object) -> bool:
        """Whether the annotation identifies an injectable service."""
        ...

    def available(self, func: Callable[..., Any]) -> bool:
        """Whether the dependencies of an operation are available."""
        ...

    def resolve[T](self, kind: type[T]) -> T:
        """Return the service for this injectable type."""
        ...

    def lets(self, kind: type[OperationLet]) -> list[tuple[ModuleRecord, OperationLet]]:
        """List operations with their owning records."""
        ...

    def invoke(self, operation: OperationLet, /, **kwargs: object) -> object:
        """Invoke an operation with caller-supplied arguments."""
        ...

    @property
    def settings(self) -> Settings:
        """Read the updater host settings."""
        ...

    @property
    def config(self) -> Config:
        """Read the updater host configuration."""
        ...
