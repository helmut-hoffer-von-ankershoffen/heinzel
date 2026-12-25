"""What configuration declares: the files Heinzelmännchen looks at, module settings models, list changes.

The declarative half of `heinzel.kernel._config`, which stays the published path; the loader and the editor interface
are services (`heinzel.services.core._config`). Classes keep the published path as their `__module__`, so pickles and
resident processes of older releases keep reading them there.

`section_values` carries the TOML table of the section being loaded from the loader to `ModuleSettings`.
"""

from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, ClassVar, Literal

from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

_PUBLISHED_MODULE = "heinzel.kernel._config"

APP_NAME = "hz"
FILENAME = "config.toml"
PROJECT_FILENAME = "hz.toml"
KERNEL_SECTION = "hz"

Scope = Literal["site", "user", "project", "explicit"]
WritableScope = Literal["user", "project"]


@dataclass(frozen=True, slots=True)
class ConfigFile:
    """A configuration file Heinzelmännchen looks at, whether or not it exists."""

    __module__ = _PUBLISHED_MODULE

    scope: Scope
    path: Path

    @property
    def exists(self) -> bool:
        """Whether the file is there."""
        return self.path.is_file()


section_values: ContextVar[Mapping[str, Any]] = ContextVar("heinzel_config_section", default=MappingProxyType({}))
"""The TOML table of the section being loaded; the loader sets it around building a settings model."""


FIRST_PARTY_ALLOWED: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "heinzel_clock": frozenset({"zones", "working_hours"}),
        "heinzel_example": frozenset({"greeting"}),
        "heinzel_sm": frozenset({"runner_label"}),
        "heinzel_weather": frozenset({"units"}),
    }
)
"""What a project may set of hz's own plugins, by import package, for a release that doesn't say so itself yet.

Clock 0.9.19, Example 0.5.5, Sm 0.9.1 and Weather 0.7.2 name the same in `allowed_in_project`, and what a class names
always counts instead. So hz and a plugin may update in either order. Issues allows nothing. Remove the list once
nobody runs an older release of the four."""


class ModuleSettings(BaseSettings):
    """Base class of settings a module declares with `module.settings(...)`.

    Values come from the module's TOML table and its `HZ_<MODULE>__<FIELD>` environment variables. Instances are
    built by the kernel and injected by type, like services.
    """

    __module__ = _PUBLISHED_MODULE

    model_config = SettingsConfigDict(extra="ignore", frozen=True)

    section_title: ClassVar[str | None] = None
    """What Settings in the web app calls the module's section, e.g. `Notifications`; its name when none."""

    refused_on_write: ClassVar[dict[str, frozenset[str]]] = {}
    """Values per field that an old configuration may still hold and loads without failing, but that `hz system config
    set` refuses to write, e.g. a role that is no longer offered."""

    known_on_write: ClassVar[dict[str, Mapping[str, str]]] = {}
    """The only values per field that `hz system config set` takes, each with what it stores, for a field that loads
    any other stored value as its default, e.g. an update channel only a newer hz knows."""

    allowed_in_project: ClassVar[frozenset[str]] = frozenset()
    """The only fields a project `hz.toml` may set. A repository someone else controls must not decide what runs, where
    data goes, what it costs or what hz keeps, so name a field here only when none of that hangs on it. Every other
    field comes from the site, user and `HZ_CONFIG` files and the environment; hz names the keys a project file sets
    anyway."""

    ignored_in_project: ClassVar[frozenset[str]] = frozenset()
    """Fields that are the person's own decision: a project `hz.toml` never sets them, even if `allowed_in_project`
    names them too, and neither does a chat (ADR 0045). Core names every field of its own settings in one of the two."""

    own_adapters: ClassVar[Mapping[str, str]] = {}
    """The field that names the connector of a capability for this module alone, by capability, e.g. `{"tracker":
    "tracker"}`. It serves whatever the module declares for that capability, whichever connector `[capabilities]`
    binds, and nothing does while the field is empty. Built-in modules only (ADR 0141)."""

    @classmethod
    def user_only_fields(cls) -> frozenset[str]:
        """The fields a project `hz.toml` can't set: all that are not named as allowed."""
        allowed = cls.allowed_in_project
        if allowed is ModuleSettings.allowed_in_project:  # the class names none
            allowed = FIRST_PARTY_ALLOWED.get(cls.__module__.partition(".")[0], allowed)
        return frozenset(cls.model_fields) - (allowed - cls.ignored_in_project)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Explicit arguments, then environment, then the TOML table, then secrets files."""
        del dotenv_settings  # configuration lives in TOML files and the environment, not in .env files
        return (init_settings, env_settings, _SectionSource(settings_cls), file_secret_settings)


class _SectionSource(PydanticBaseSettingsSource):
    """Hands the TOML table of the section being loaded to pydantic-settings."""

    __module__ = _PUBLISHED_MODULE

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:  # pragma: no cover
        """Unused; `__call__` returns the whole table at once."""
        del field
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        """The section's values; unknown keys are ignored by the model."""
        return dict(section_values.get())


SectionSource = _SectionSource
"""The source under a public name for the published path, which keeps the class's own name, `_SectionSource`."""


@dataclass(frozen=True, slots=True)
class ConfigListChange:
    """A string-list write and its actual membership changes, observed under one configuration lock."""

    __module__ = _PUBLISHED_MODULE

    values: tuple[str, ...]
    added: frozenset[str]
    removed: frozenset[str]
