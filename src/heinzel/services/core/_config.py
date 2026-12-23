"""Layered configuration: TOML files from several scopes, overridden by environment variables.

Precedence, lowest first:

1. defaults declared on the settings models;
2. `site`: the machine-wide file, e.g. `/Library/Application Support/hz/config.toml` or `/etc/xdg/hz/config.toml`;
3. `user`: the user's file: `$HZ_CONFIG_HOME/config.toml`, else `$XDG_CONFIG_HOME/hz/config.toml`, else the
   platform's default (`~/Library/Application Support/hz/config.toml` on macOS, `~/.config/hz/config.toml` on Linux);
4. `project`: the nearest `hz.toml` in the working directory or above, shared by a team in its repository;
5. `explicit`: the file named by `HZ_CONFIG`;
6. environment variables: `HZ_<FIELD>` for the kernel, `HZ_<MODULE>__<FIELD>` for modules.

Kernel settings live in the `[hz]` table, module settings in a table named after the module's qualified name
(`[example]`, `[system.changelog]`).

The loader and the editor interface of `heinzel.kernel._config`, which stays the published path: classes keep it as
their `__module__`, and `Config.load` and `config_files` look up `config_files`, `user_config_dir` and `platformdirs`
there at call time when it is loaded, so setting one on the published path (a test's `monkeypatch`) still applies.
"""

import json
import os
import sys
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import platformdirs
from pydantic import ValidationError
from pydantic_settings import EnvSettingsSource

from heinzel.services.core._refused_value import NOT_VALID, other_values, without_value
from heinzel.spec._config import (
    APP_NAME,
    FILENAME,
    KERNEL_SECTION,
    PROJECT_FILENAME,
    ConfigFile,
    ConfigListChange,
    ModuleSettings,
    WritableScope,
    section_values,
)
from heinzel.spec._errors import HeinzelError

_PUBLISHED_MODULE = "heinzel.kernel._config"


def _published[T](name: str, default: T) -> T:
    """`name` on the published path when that module is loaded, else `default`: read on every call."""
    published = sys.modules.get(_PUBLISHED_MODULE)
    return default if published is None else cast("T", vars(published).get(name, default))


def _working_directory() -> Path:
    """The working directory, or the home directory when it was deleted while a process still runs in it."""
    try:
        return Path.cwd()
    except FileNotFoundError:
        return Path.home()


def settings_of[S: ModuleSettings](model: type[S], table: Mapping[str, Any], prefix: str) -> S:
    """`model` from a table of a file and the variables with `prefix`; a refusal of this one quotes the value."""
    token = section_values.set(table)
    try:
        return model(_env_prefix=prefix)  # pyright: ignore[reportCallIssue] - pydantic-settings init option
    finally:
        section_values.reset(token)


def _with_others(model: type[ModuleSettings], table: Mapping[str, Any], prefix: str) -> ValidationError | None:
    """How `model` refuses the same settings with other values; what both refusals say holds none of the values."""
    given = {field_name(key): value for key, value in table.items()} | EnvSettingsSource(model, env_prefix=prefix)()
    try:
        settings_of(model, cast("dict[str, Any]", other_values(given)), f"{prefix}OTHERS__")
    except ValidationError as refused:
        return refused
    except Exception:  # noqa: BLE001 - a check that breaks on them says nothing, so its words are not told
        return None
    return None


def env_prefix(section: str) -> str:
    """Environment variable prefix of a section: `HZ_` for the kernel, `HZ_<MODULE>__` for modules."""
    if section == KERNEL_SECTION:
        return "HZ_"
    return f"HZ_{section.upper().replace('.', '_').replace('-', '_')}__"


@dataclass(frozen=True, slots=True)
class Config:
    """The configuration files in precedence order and their merged content."""

    __module__ = _PUBLISHED_MODULE

    files: tuple[ConfigFile, ...]
    data: Mapping[str, Any]
    layers: tuple[tuple[ConfigFile, Mapping[str, Any]], ...] = ()
    """The content of each existing file, lowest precedence first; `data` is their merge."""

    @classmethod
    def load(cls, cwd: Path | None = None) -> "Config":
        """Find and merge the configuration files for the working directory; the home directory when that is gone.

        Raises:
            HeinzelError: If a configuration file can't be read or is not valid TOML.
        """
        find = cast("Callable[[Path], tuple[ConfigFile, ...]]", _published("config_files", config_files))
        return cls._read(find(cwd or _working_directory()))

    def reread(self) -> "Config":
        """The same files read again now, so a long-running head sees what was written since.

        A configuration none of whose files exists (one built in code, as tests do) is kept as it is.

        Raises:
            HeinzelError: If a configuration file can't be read or is not valid TOML.
        """
        return self._read(self.files) if any(file.exists for file in self.files) else self

    @classmethod
    def _read(cls, files: tuple[ConfigFile, ...]) -> "Config":
        data: dict[str, Any] = {}
        layers: list[tuple[ConfigFile, Mapping[str, Any]]] = []
        for file in files:
            if file.exists:
                try:
                    content = tomllib.loads(file.path.read_bytes().decode())  # bytes: no newline translation
                except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
                    msg = f"{file.path} is not valid TOML: {exc}. Correct it in a text editor."
                    raise HeinzelError(msg) from exc
                except OSError as exc:
                    msg = f"{file.path} can't be read: {exc.strerror}. Make it readable for your user."
                    raise HeinzelError(msg) from exc
                layers.append((file, content))
                merge_tables(data, content)
        return cls(files=files, data=data, layers=tuple(layers))

    @classmethod
    def empty(cls) -> "Config":
        """No files, no values: only defaults and environment variables apply."""
        return cls(files=(), data={})

    def section(self, name: str) -> dict[str, Any]:
        """The table for a dotted section name, e.g. `system.changelog`; empty if absent."""
        table: dict[str, Any] = dict(self.data)
        for part in name.split("."):
            table = as_table(table.get(part)) or {}
        return table

    def project_keys(self, section: str, fields: frozenset[str]) -> list[str]:
        """Keys of `section` among `fields` that the project file sets (`-` and `_` alike); never their values."""
        project = [content for file, content in self.layers if file.scope == "project"]
        table = Config(files=(), data=project[0]).section(section) if project else {}
        return sorted(key for key in table if field_name(key) in fields)

    def settings[S: ModuleSettings](self, model: type[S], section: str, *, renamed_from: str | None = None) -> S:
        """Build `model` from this configuration's `section` and the section's environment variables.

        A project file sets only the fields in `model.allowed_in_project`, and those only to values that fit
        (`refused_in_project`); the others keep the other files' values. With `renamed_from`, the section's old name,
        the old table and its `HZ_<OLD>__*` variables fill in every key the new ones don't set, for the one release a
        renamed module reads both (ADR 0051).

        Raises:
            ValidationError: If a value is wrong; it says which and why, never the value (`_refused_value`).
        """
        return self._built(model, section, renamed_from)[0]

    def refused_in_project(
        self, model: type[ModuleSettings], section: str, *, renamed_from: str | None = None
    ) -> dict[str, str]:
        """The project file's values that don't fit and so don't count: `section.key` with what is wrong, no value.

        Empty when the settings can't be built without them either: then the person's own are to be corrected.
        """
        if not self._set_by_project(model, section, renamed_from):
            return {}
        try:
            refused = self._built(model, section, renamed_from)[1]
        except Exception:  # noqa: BLE001 - whoever needs these settings is told; a list of the project's stops nothing
            return {}
        return {
            f"{name}.{key}": why
            for name in (section, renamed_from)
            if name is not None
            for field, why in refused.items()
            for key in self.project_keys(name, frozenset({field}))
        }

    def _built[S: ModuleSettings](
        self, model: type[S], section: str, renamed_from: str | None
    ) -> tuple[S, dict[str, str]]:
        """The settings, and the fields a project sets to what doesn't fit, with what is wrong with each.

        A repository someone else controls must not stop hz: without its wrong values, it goes by the others.

        Raises:
            ValidationError: If the other files, or a variable, hold a wrong value.
        """
        prefix, refused = env_prefix(section), dict[str, str]()
        while True:
            table = self._table(model, section, renamed_from, frozenset(refused))
            try:
                return settings_of(model, table, prefix), refused
            except Exception as problem:
                # A check of a plugin's own may break in any way; only a project's value may cause that unseen.
                theirs = self._set_by_project(model, section, renamed_from) - frozenset(refused)
                told = (
                    without_value(problem, model.model_fields, _with_others(model, table, prefix))
                    if isinstance(problem, ValidationError)
                    else None
                )
                if told is None and not theirs:
                    raise
            if not theirs and told is not None:
                raise told  # outside the handler, so that no traceback leads to the first one
            said = {} if told is None else {str(e["loc"][0]): e["msg"] for e in reversed(told.errors()) if e["loc"]}
            wrong = theirs & frozenset(said) or self._wrong_alone(model, section, renamed_from, theirs) or theirs
            refused |= {name: said.get(name, NOT_VALID) for name in sorted(wrong)}

    def _set_by_project(self, model: type[ModuleSettings], section: str, renamed_from: str | None) -> frozenset[str]:
        """The fields the project's file sets and may set."""
        allowed = frozenset(model.model_fields) - model.user_only_fields()
        names = [section] if renamed_from is None else [section, renamed_from]
        return frozenset(field_name(key) for name in names for key in self.project_keys(name, allowed))

    def _wrong_alone(
        self, model: type[ModuleSettings], section: str, renamed_from: str | None, theirs: frozenset[str]
    ) -> frozenset[str]:
        """Those of `theirs` that don't fit even as the only one the project sets, when the refusal names none."""
        every = self._set_by_project(model, section, renamed_from)

        def fits(name: str) -> bool:
            try:
                settings_of(model, self._table(model, section, renamed_from, every - {name}), env_prefix(section))
            except Exception:  # noqa: BLE001 - as in `_built`
                return False
            return True

        return frozenset(name for name in theirs if not fits(name))

    def _table(
        self, model: type[ModuleSettings], section: str, renamed_from: str | None, left_out: frozenset[str]
    ) -> dict[str, Any]:
        """The trusted table under the section's names, without the fields `left_out` of the project's file."""
        table = self.trusted_section(model, section, left_out)
        if renamed_from is None:
            return table
        legacy = (
            self.trusted_section(model, renamed_from, left_out)
            | EnvSettingsSource(model, env_prefix=env_prefix(renamed_from))()
        )
        # Keyed by field, so `retention-days` in the new table overrides `retention_days` from the old one.
        return {field_name(k): v for k, v in legacy.items()} | {field_name(k): v for k, v in table.items()}

    def renamed_keys(self, model: type[ModuleSettings], renamed_from: str) -> list[str]:
        """What still sets `model`'s settings under a renamed section: `old.key` in a file, `HZ_OLD__KEY` variables."""
        keys = [f"{renamed_from}.{key}" for key in self.section(renamed_from) if field_name(key) in model.model_fields]
        prefix = env_prefix(renamed_from)
        names = {f"{prefix}{name}".upper() for name in model.model_fields}
        return sorted(keys) + sorted(name for name in os.environ if name.upper() in names)

    def trusted_section(
        self, model: type[ModuleSettings], section: str, left_out: frozenset[str] = frozenset()
    ) -> dict[str, Any]:
        """`section`'s table, where the project's file decides only what `model` allows a project to set.

        Whatever else that file holds is left out, not only the names of fields: a field may have other names. So are
        the fields `left_out`, whose values there don't fit.
        """
        table = self.section(section)
        if any(file.scope == "project" for file, _ in self.layers):
            allowed = frozenset(model.model_fields) - model.user_only_fields() - left_out
            trusted: dict[str, Any] = {}
            for file, content in self.layers:
                if file.scope != "project":
                    merge_tables(trusted, content)
            others = Config(files=(), data=trusted).section(section)
            table = {k: v for k, v in table.items() if field_name(k) in allowed}
            table |= {k: v for k, v in others.items() if field_name(k) not in allowed}
        return table


def config_files(cwd: Path) -> tuple[ConfigFile, ...]:
    """The files Heinzelmännchen reads, lowest precedence first."""
    dirs = _published("platformdirs", platformdirs)
    user = _published("user_config_dir", user_config_dir)
    files = [ConfigFile("site", dirs.site_config_path(APP_NAME) / FILENAME), ConfigFile("user", user() / FILENAME)]
    project = next((d / PROJECT_FILENAME for d in (cwd, *cwd.parents) if (d / PROJECT_FILENAME).is_file()), None)
    if project:
        files.append(ConfigFile("project", project))
    if explicit := os.environ.get("HZ_CONFIG"):
        files.append(ConfigFile("explicit", Path(explicit).expanduser()))
    return tuple(files)


def user_config_dir() -> Path:
    """The user's configuration directory; XDG_CONFIG_HOME is honoured on macOS too, as CLI users expect."""
    if explicit := os.environ.get("HZ_CONFIG_HOME"):
        return Path(explicit).expanduser()
    if xdg := os.environ.get("XDG_CONFIG_HOME"):
        return Path(xdg).expanduser() / APP_NAME
    found: Path = _published("platformdirs", platformdirs).user_config_path(APP_NAME)
    return found


def field_name(key: str) -> str:
    """The settings field a TOML key sets: `code-host` and `code_host` both set `code_host`."""
    return key.replace("-", "_")


def as_table(value: object) -> dict[str, Any] | None:
    """A TOML table as a plain dict, or None if `value` isn't one."""
    return dict(cast("Mapping[str, Any]", value)) if isinstance(value, Mapping) else None


def merge_tables(target: dict[str, Any], source: Mapping[str, Any]) -> None:
    """Merge `source` into `target`, table by table, so later files override single keys, not whole tables."""
    for key, value in source.items():
        existing, incoming = as_table(target.get(key)), as_table(value)
        if existing is not None and incoming is not None:
            merge_tables(existing, incoming)
            target[key] = existing
        else:
            target[key] = incoming if incoming is not None else value


class ConfigEditor:
    """Changes configuration files the way `hz system config set` does; provided by `system.config` (ADR 0032).

    Setup steps ask for it by type. Values are validated against the setting's model before anything is written.
    The kernel declares the interface; `system.config` implements it, so plugins depend on the kernel only.
    """

    __module__ = _PUBLISHED_MODULE

    def write(self, key: str, value: object, scope: WritableScope = "user") -> Path:
        """Validate `value` for the setting `key` (`section.key`, e.g. `clock.zones`) and write it to the file.

        Raises:
            HeinzelError: If the key is unknown or the value is invalid for it.
        """
        raise NotImplementedError

    def replace(self, key: str, stored: str, value: str) -> bool:
        """Write `value` to the user's file only where the file still has `stored`, both under its lock; whether it did.

        Raises:
            HeinzelError: If the key or value is invalid or the configuration lock is unsafe.
        """
        raise NotImplementedError

    def change_list(
        self,
        key: str,
        *,
        add: tuple[str, ...] = (),
        remove: tuple[str, ...] = (),
        scope: WritableScope = "user",
    ) -> ConfigListChange:
        """Atomically merge/remove entries and report actual insertions without claiming pre-existing values.

        Raises:
            HeinzelError: If the setting is not a writable string collection or a higher-priority source controls it.
        """
        raise NotImplementedError

    def unset(self, key: str, scope: WritableScope = "user") -> Path:
        """Remove the setting `key` from the file, so its default applies again.

        Raises:
            HeinzelError: If the key is unknown or not set in that file.
        """
        raise NotImplementedError


def toml_value(value: object) -> str:
    """A TOML literal for a JSON-compatible value: `true`, `3`, `"text"`, `["a", "b"]`, `{ name = "x" }`."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Mapping):
        items = cast("Mapping[str, object]", value).items()
        pairs = ", ".join(f"{toml_key(str(key))} = {toml_value(item)}" for key, item in items)
        return f"{{ {pairs} }}" if pairs else "{}"
    if isinstance(value, list | tuple):
        return "[" + ", ".join(toml_value(item) for item in cast("list[object]", value)) + "]"
    return json.dumps(value, ensure_ascii=False)


def toml_key(key: str) -> str:
    """A TOML key: bare when it may be, else quoted."""
    bare = key.isascii() and key and all(c.isalnum() or c in "-_" for c in key)
    return key if bare else json.dumps(key, ensure_ascii=False)


def config_file_stamp(config: Config) -> tuple[tuple[str, int, int] | None, ...]:
    """What changes when a configuration file is written: each file's modification time and size, or None if absent."""
    stamps: list[tuple[str, int, int] | None] = []
    for file in config.files:
        try:
            stat = file.path.stat()
        except OSError:
            stamps.append(None)
        else:
            stamps.append((str(file.path), stat.st_mtime_ns, stat.st_size))
    return tuple(stamps)
