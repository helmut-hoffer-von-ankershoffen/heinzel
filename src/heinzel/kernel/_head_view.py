"""Operation discovery at the kernel boundary shared by all heads."""

from collections.abc import Mapping
from typing import Any, Protocol

from heinzel.kernel._config import Config, ModuleSettings
from heinzel.kernel._kernel import ModuleRecord
from heinzel.kernel._layers import LayerStack
from heinzel.kernel._lets import Let, OperationLet
from heinzel.kernel._settings import Settings
from heinzel.spec._kernel_view import KernelView


class OperationKernel(KernelView, Protocol):
    """Service access and operation invocation for domain consumers."""

    def lets(self, kind: type[OperationLet]) -> list[tuple[ModuleRecord, OperationLet]]:
        """List operations with their owning records."""
        ...

    def invoke(self, operation: OperationLet, /, **kwargs: object) -> object:
        """Invoke an operation with caller-supplied arguments."""
        ...


class HeadKernel(KernelView, Protocol):
    """Extend the service boundary with the existing operation registry."""

    def lets[L: Let](self, kind: type[L]) -> list[tuple[ModuleRecord, L]]:
        """List matching declarations in module order."""
        ...

    def children(self, qualname: str | None) -> tuple[ModuleRecord, ...]:
        """List the registry's direct children."""
        ...

    @property
    def settings(self) -> Settings:
        """Read the host settings."""
        ...

    @property
    def config(self) -> Config:
        """Read the host config."""
        ...

    @property
    def modules(self) -> tuple[ModuleRecord, ...]:
        """Read the host modules."""
        ...

    @property
    def errors(self) -> Mapping[str, str]:
        """Read the host errors."""
        ...

    def invoke(self, operation: OperationLet, /, **kwargs: Any) -> Any:  # noqa: ANN401 - operation arguments and results
        """Expose invoke to transport adapters."""
        ...

    def module(self, qualname: str) -> ModuleRecord:
        """Expose module to transport adapters."""
        ...

    def settings_of(self) -> list[tuple[str, ModuleSettings]]:
        """Return the settings actually loaded by the invocation backend."""
        ...

    def fresh_settings(self) -> Settings:
        """Expose fresh_settings to transport adapters."""
        ...

    def layer_stack(self, layer: str | None = None) -> LayerStack:
        """Expose layer_stack to transport adapters."""
        ...

    def resolve_builtin_service[T](self, kind: type[T], owner: str) -> T:
        """Expose resolve_builtin_service to transport adapters."""
        ...

    def resolve_registered_service[T](self, kind: type[T], record: ModuleRecord) -> T:
        """Expose resolve_registered_service to transport adapters."""
        ...
