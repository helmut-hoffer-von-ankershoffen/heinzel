"""What a project's `hz.toml` sets in vain, not allowed or not valid: named by the CLI and by doctor (ADR 0028)."""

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
    return [
        f"{section}.{key}"
        for model, names in _models(kernel, config)
        for section in names
        for key in config.project_keys(section, model.user_only_fields())
    ]


def invalid_project_settings(kernel: _Kernel, config: Config | None = None) -> dict[str, str]:
    """`section.key` of what the project's `hz.toml` may set but sets to an invalid value: why, never the value."""
    config = config or kernel.config
    return {
        key: why
        for model, (section, *old) in _models(kernel, config)
        for key, why in config.refused_in_project(model, section, renamed_from=old[0] if old else None).items()
    }


def _models(kernel: _Kernel, config: Config) -> list[tuple[type[ModuleSettings], tuple[str, ...]]]:
    """Every settings model with its section and the section's old name; none where no project's file is read."""
    if not any(file.scope == "project" for file, _ in config.layers):
        return []
    models: list[tuple[type[ModuleSettings], tuple[str, ...]]] = [
        (Settings, (KERNEL_SECTION,)),
        (CapabilitySettings, (CAPABILITIES_SECTION,)),
    ]
    for record, let in kernel.lets(SettingsLet):
        old = record.module.renamed_from if record.parent is None else None
        models.append((let.model, (record.qualname, old) if old else (record.qualname,)))
    return models


def environment_name(key: str) -> str:
    """The environment variable of the setting `key` (`section.name`), which one project can set for itself."""
    section, _, name = key.rpartition(".")
    return f"{env_prefix(section)}{name.upper().replace('-', '_')}"


__all__ = ["environment_name", "ignored_project_settings", "invalid_project_settings"]
