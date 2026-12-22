"""What a project's `hz.toml` sets though a project can't: named by the CLI in one line and by doctor (ADR 0028)."""

from collections.abc import Iterable
from typing import Any, Protocol

from heinzel.services.core._config import Config, env_prefix
from heinzel.services.core._settings import Settings
from heinzel.spec._basic_lets import Let
from heinzel.spec._capability_bindings import CAPABILITIES_SECTION, CapabilitySettings
from heinzel.spec._config import KERNEL_SECTION, ModuleSettings
from heinzel.spec._lets import SettingsLet


class _Kernel(Protocol):
    """What is read of the kernel: its files, and which module declares which settings."""

    @property
    def config(self) -> Config: ...

    def lets[L: Let](self, kind: type[L], /) -> Iterable[tuple[Any, L]]: ...


def ignored_project_settings(kernel: _Kernel, config: Config | None = None) -> list[str]:
    """`section.key` of every setting the project's `hz.toml` sets though a project can't; none of them applies.

    `config` is the configuration read again, for a head that keeps running; the kernel's own when not given.
    """
    config = config or kernel.config
    if not any(file.scope == "project" for file, _ in config.layers):
        return []
    models: list[tuple[str, type[ModuleSettings]]] = [
        (KERNEL_SECTION, Settings),
        (CAPABILITIES_SECTION, CapabilitySettings),
    ]
    for record, let in kernel.lets(SettingsLet):
        models.append((record.qualname, let.model))
        if record.parent is None and record.module.renamed_from:
            models.append((record.module.renamed_from, let.model))
    return [
        f"{section}.{key}"
        for section, model in models
        for key in config.project_keys(section, model.user_only_fields())
    ]


def environment_name(key: str) -> str:
    """The environment variable of the setting `key` (`section.name`), which one project can set for itself."""
    section, _, name = key.rpartition(".")
    return f"{env_prefix(section)}{name.upper().replace('-', '_')}"


__all__ = ["environment_name", "ignored_project_settings"]
