"""Service of the config submodule."""

__lazy_modules__ = [
    "heinzel.modules.system.config._models",
    "heinzel.modules.system.config._options",
    "heinzel.modules.system.config._reveal",
    "heinzel.modules.system.config._schema",
]

import fcntl
import os
import shlex
import shutil
import stat
import sys
import tempfile
import tomllib
from collections.abc import Collection, Generator, Iterable
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any, Literal, TypeGuard, cast

import tomlkit
from pydantic import ValidationError
from pydantic.fields import FieldInfo
from pydantic_core import to_jsonable_python
from tomlkit.exceptions import ParseError

from heinzel import Config, ConfigEditor, ConfigListChange, CurrentUser, HeinzelError, Kernel, ModuleSettings
from heinzel.kernel import (
    FILENAME,
    KERNEL_SECTION,
    PROJECT_FILENAME,
    ConfigFile,
    env_prefix,
    feature_catalog,
    jsonable,
    toml_value,
    user_config_dir,
)
from heinzel.modules.system.config._models import (
    ConfigFileInfo,
    ConfigReport,
    ConfigRevealed,
    RevealScope,
    SettingInfo,
    SettingRevealed,
)
from heinzel.modules.system.config._options import apply, lookup
from heinzel.modules.system.config._reveal import Revealer
from heinzel.modules.system.config._schema import reference_hints, setting_schemas
from heinzel.services.core._chat_limits import check_setting_write
from heinzel.services.core._config import field_name, settings_of
from heinzel.services.core._config_problem import tables_of
from heinzel.services.core._heinzel_news import tell
from heinzel.services.core._project_settings import ignored_project_settings
from heinzel.spec._capability_bindings import CAPABILITIES_SECTION

MASKED = "**********"
"""What a secret setting shows, also a wrong one, as pydantic writes it."""
HEADER = """\
# Heinzelmännchen configuration.
# Precedence, lowest first: defaults < site < user (this file) < project hz.toml < $HZ_CONFIG < environment.
# Uncomment a line to override its default. `hz system config show` prints what is in effect.
"""

Scope = Literal["user", "project"]
PLACEHOLDER_LIST: list[str] = ["first", "second"]  # the example for a list setting that is empty


def _default(field: FieldInfo) -> Any:  # noqa: ANN401 - a setting's default is any JSON value
    """A field's default as JSON (a factory's, computed now), or None when it has none."""
    if field.is_required() or field.default_factory is not None:
        return (
            None if field.default_factory is None else to_jsonable_python(field.get_default(call_default_factory=True))
        )
    return to_jsonable_python(field.default)


class ConfigService(ConfigEditor):
    """Explains and initializes configuration."""

    def __init__(self, kernel: Kernel) -> None:
        """Create the service; the kernel is injected."""
        self._kernel = kernel
        self.revealer = Revealer(sys.platform, shutil.which, os.environ)
        """This machine's file manager; tests replace it so nothing opens."""

    def report(self, *, options: bool = False) -> ConfigReport:
        """The files Heinzelmännchen reads, every setting in effect, and whether a file can be revealed here.

        With `options`, each setting a module offers values for (`module.options`) lists them, as Settings shows.
        """
        # Read now, not as booted: `hz ui serve` keeps running while it and terminals change the files.
        config = self._kernel.config.reread()
        found = [(section, *self._in_effect(config, model, section)) for model, section in tables_of(self._kernel)]
        sections = [(section, settings) for section, settings, _ in found]
        wrong = {(section, key): value for section, _, values in found for key, value in values.items()}
        schemas = {type(settings): setting_schemas(type(settings)) for _, settings in sections}
        for section, settings in sections:
            if section == "hz" and "features" in schemas[type(settings)]:
                schemas[type(settings)]["features"]["x-feature-catalog"] = feature_catalog()
        if options:
            by_key = {
                f"{section}.{key}": schemas[type(settings)].get(key)
                for section, settings in sections
                for key in type(settings).model_fields
            }
            apply(by_key, lookup(self._kernel))
        environment = _variables()
        not_theirs = {section: _not_theirs(config, type(settings), section) for section, settings in sections}
        return ConfigReport(
            files=[self._file(file) for file in config.files],
            ignored_in_project=ignored_project_settings(self._kernel, config),
            can_reveal=self.revealer.unsupported() is None,
            file_manager=self.revealer.file_manager,
            settings=[
                SettingInfo(
                    section=section,
                    key=key,
                    value=to_jsonable_python(wrong.get((section, key), getattr(settings, key))),
                    env=f"{env_prefix(section)}{key.upper()}",
                    description=field.description or "",
                    section_title=type(settings).section_title,
                    default=_default(field),
                    source=self._source(config, section, key, not_theirs[section], environment),
                    json_schema=schemas[type(settings)].get(key),
                )
                for section, settings in sections
                for key, field in type(settings).model_fields.items()
                if self._permitted(field)
            ],
        )

    def _in_effect(
        self, config: Config, model: type[ModuleSettings], section: str
    ) -> tuple[ModuleSettings, dict[str, Any]]:
        """A table's settings as the files say now, and beside them each value they don't accept, as it is written.

        So one wrong value never hides the others, and a person sees it where they correct it. A head that started
        with valid settings keeps showing those.
        """
        try:
            return config.settings(model, section), {}
        except ValidationError as exc:
            bad = {str(error["loc"][0]) for error in exc.errors() if error["loc"]}
        try:
            read_first = {KERNEL_SECTION: self._kernel.settings, CAPABILITIES_SECTION: self._kernel.capability_settings}
            return read_first.get(section) or self._kernel.resolve(model), {}
        except ValidationError:  # it was wrong when hz started
            table = {field_name(key): value for key, value in config.trusted_section(model, section).items()}
        good = {key: value for key, value in table.items() if key not in bad}
        try:
            settings = Config(files=(), data=_nest(section, good)).settings(model, section)
        except ValidationError:  # a variable sets it, or a rule across the table's settings refuses them
            settings = model.model_construct()
        fields = {name: field for name, field in model.model_fields.items() if name in bad}
        return settings, {
            name: MASKED if "Secret" in str(field.annotation) else table[name]
            for name, field in fields.items()
            if name in table
        }

    @staticmethod
    def _source(config: Config, section: str, key: str, user_only: frozenset[str], environment: frozenset[str]) -> str:
        """Which layer the value in effect comes from: the environment, the last file that sets it, or the default."""
        if f"{env_prefix(section)}{key}".upper() in environment:
            return "env"
        for file, content in reversed(config.layers):
            if file.scope == "project" and key in user_only:
                continue  # ignored there (ADR 0028), so another layer decides
            table = Config(files=(), data=content).section(section)
            if key in table or key.replace("_", "-") in table:
                return str(file.scope)
        return "default"

    def reveal(self, scope: RevealScope) -> ConfigRevealed:
        """Show the site, user or project configuration file in this machine's file manager; nothing is created."""
        path = next((f.path for f in self._kernel.config.files if f.scope == scope), None)
        if path is None and scope == "user":
            path = user_config_dir() / FILENAME
        if path is None:
            supported = self.revealer.unsupported() is None
            message = (
                f"There is no project {PROJECT_FILENAME} in {Path.cwd()} or above; "
                "`hz system config set KEY VALUE --scope project` creates one here."
                if scope == "project"
                else f"Heinzelmännchen reads no {scope} configuration file here."
            )
            return ConfigRevealed(scope=scope, path=None, supported=supported, opened=False, message=message)
        done = self.revealer.reveal(path)
        return ConfigRevealed(
            scope=scope, path=path, supported=done.supported, opened=done.opened, message=done.message
        )

    def reveal_setting(self, key: str) -> SettingRevealed:
        """Show the file or folder a path setting names, such as `hz.log_dir`, in this machine's file manager.

        Raises:
            HeinzelError: If the setting isn't a path, or is not set.
        """
        setting = self.get(key)
        schema = setting.json_schema or {}
        # A path, or `Path | None`: the format is on the schema or on its one branch that isn't null.
        branches = cast("list[dict[str, Any]]", [schema, *schema.get("anyOf", [])])
        if not any(branch.get("format") == "path" for branch in branches):
            several = cast("dict[str, Any]", schema.get("items") or {}).get("format") == "path"
            msg = (
                f"{key} holds several paths; open them one by one in your file manager."
                if several
                else f"{key} isn't a file or folder setting; only those can be shown in a file manager."
            )
            raise HeinzelError(msg)
        if not isinstance(setting.value, str) or not setting.value:
            msg = f"{key} is not set, so there is nothing to show."
            raise HeinzelError(msg)
        path = Path(setting.value).expanduser()
        if not path.is_absolute():
            # Relative to whichever directory hz runs in, which is not what the file that set it meant.
            msg = f"{key} is the relative path {path}; set it to a full path to show it."
            raise HeinzelError(msg)
        done = self.revealer.reveal(path)
        return SettingRevealed(key=key, path=path, supported=done.supported, opened=done.opened, message=done.message)

    def init(self, path: Path | None = None, *, force: bool = False) -> Path:
        """Write a configuration file listing every setting, commented out, with its description and default.

        Raises:
            HeinzelError: If the file exists and `force` is not set.
        """
        check_setting_write(f"{KERNEL_SECTION}.*")  # a new file replaces every setting
        target = path or user_config_dir() / FILENAME
        if target.exists() and not force:
            msg = f"{target} already exists; pass --force to overwrite it."
            raise HeinzelError(msg)
        lines = [HEADER]
        current = None
        for setting in self.report().settings:
            if setting.section != current:
                current = setting.section
                lines.append(f"\n[{current}]")
            lines.append(f"# {setting.description}{reference_hints(setting.json_schema)}")
            # TOML has no null: a setting without a default gets a hint instead of an assignment that wouldn't parse.
            if setting.value is None:
                lines.append(f"# {setting.key}: not set by default")
            else:
                lines.append(f"# {setting.key} = {toml_value(setting.value)}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return target

    def get(self, key: str) -> SettingInfo:
        """The setting `section.key` in effect, e.g. `hz.log_level` or `example.greeting`."""
        section, name, model = self._locate(key)
        self._require(model.model_fields[name])
        return next(s for s in self.report().settings if s.section == section and s.key == name)

    def set(self, key: str, value: str, scope: Scope = "user") -> Path:
        """Validate `value` for the setting `key` and write it to the user or project configuration file.

        `value` is read as a TOML value when it parses as one (`true`, `3`, `["a", "b"]`), otherwise as a string.
        Comments and formatting of the file are kept.

        Raises:
            HeinzelError: If the key is unknown or the value is invalid for it.
        """
        return self.write(key, _parse_value(value), scope)

    def write(self, key: str, value: object, scope: Scope = "user") -> Path:
        """Validate and write one setting while serializing normal writers of the same configuration file.

        Raises:
            HeinzelError: If the key/value is invalid or the configuration lock is unsafe.
        """
        with _serialized(self._scope_file(scope)):
            return self._write(key, value, scope)

    def replace(self, key: str, stored: str, value: str) -> bool:
        """Write `value` to the user's file only where the file still has `stored`, both under its lock; whether it did.

        What a person chose at the same moment therefore stays.

        Raises:
            HeinzelError: If the key or value is invalid or the configuration lock is unsafe.
        """
        path = self._scope_file("user")
        with _serialized(path):
            section, name, _ = self._locate(key)
            if _table(_load(path), section).get(name) != stored:
                return False
            self._write(key, value)
            return True

    def set_many(self, assign: Iterable[str], unset: Iterable[str] = (), scope: Scope = "user") -> Path:
        """Write several settings as one change: validated together, then saved in one write or not at all.

        Each of `assign` is `KEY=VALUE` with the value as `set` reads it; each of `unset` is a key whose default
        applies again (already done when the file doesn't hold it). This is how Settings applies every change that
        waits for one restart.

        Raises:
            HeinzelError: If nothing is given, a key is unknown or named twice, or any value (alone or together with
                the others) is invalid; then nothing is written.
        """
        changes = _changes(assign, unset)
        with _serialized(self._scope_file(scope)):
            config = self._kernel.config.reread()
            tables: dict[str, tuple[type[ModuleSettings], dict[str, Any]]] = {}
            writes: list[tuple[str, str, object | None]] = []
            for key, value in changes:
                section, name, model = self._locate(key, old=value is None)
                self._writable(section, name, model, None if value is None else scope)
                parsed = None if value is None else self._checked_value(key, section, name, model, value)
                _, table = tables.setdefault(section, (model, config.trusted_section(model, section)))
                if parsed is None:
                    table.pop(name, None)
                else:
                    table[name] = parsed
                writes.append((section, name, parsed))
            for section, (model, table) in tables.items():
                self._validate_together(section, model, table, {name for owner, name, _ in writes if owner == section})
            path = self._scope_file(scope)
            document = _load(path)
            for section, name, parsed in writes:
                target = _table(document, section)
                if parsed is not None:
                    target[name] = parsed
                elif name in target:
                    del target[name]
            _save(path, document)
            self._told([f"{section}.{name}" for section, name, _ in writes])
            return path

    def _told(self, keys: Iterable[str]) -> None:
        """Every open window reads the settings anew, and what a limit decides about a Heinzel."""
        parts = ("settings", "level") if any(key.startswith("heinzel.") for key in keys) else ("settings",)
        with suppress(HeinzelError):  # nobody to tell is no reason to refuse what is written
            tell(self._kernel.resolve(CurrentUser).directory.parent, "", *parts)

    def _validate_together(
        self, section: str, model: type[ModuleSettings], table: dict[str, Any], names: Collection[str]
    ) -> None:
        """Refuse a table whose settings `names` changed, when it doesn't validate because of that.

        Another setting that was wrong before stops nothing: whoever corrects two does it one after the other.

        Raises:
            HeinzelError: Naming the setting (or the section, for a rule across settings) and what fits.
        """
        after = _errors(section, model, table)
        before = _errors(section, model, self._kernel.config.reread().trusted_section(model, section))
        typed = _errors(section, model, {name: table[name] for name in names if name in table}, alone=True)
        where = next((name for name in after if not name or name in typed or name not in before), None)
        if where is None:
            return
        key = f"{section}.{where}" if where else section
        held: list[object] = [value for name, value in table.items() if name not in names]
        held += [value for name, value in os.environ.items() if name.upper().startswith(env_prefix(section))]
        if (where in names or not where) and not _quotes(after[where]["msg"], held):  # only what was typed just now
            msg = f"Invalid value for {key}: {after[where]['msg']}"
        elif where in names:
            msg = f"Invalid value for {key}: it does not fit another setting of [{section}]"
        else:
            msg = f"With this change {key} would not be valid any more"
        if where in model.model_fields:
            msg += f"\n{self._example(key, section, where, model)}"
        raise HeinzelError(msg)

    def change_list(
        self,
        key: str,
        *,
        add: tuple[str, ...] = (),
        remove: tuple[str, ...] = (),
        scope: Scope = "user",
    ) -> ConfigListChange:
        """Merge string entries under the same lock as ordinary settings writes, preserving other entries.

        Raises:
            HeinzelError: If the setting is not a writable string collection or a higher-priority source controls it.
        """
        with _serialized(self._scope_file(scope)):
            section, name, model = self._locate(key)
            self._writable(section, name, model, scope)
            config = self._kernel.config.reread()
            source = self._source(config, section, name, _not_theirs(config, model, section), _variables())
            if source in {"env", "explicit"} or (scope == "user" and source == "project"):
                msg = (
                    f"{key} is controlled by {source}; inspect it with `hz system config get {key}` before changing it."
                )
                raise HeinzelError(msg)
            current = getattr(config.settings(model, section), name)
            if not _string_collection(current):
                msg = f"{key} is not a plain list of strings; give its whole value: `hz system config set {key} VALUE`."
                raise HeinzelError(msg)
            stored = _table(_load(self._scope_file(scope)), section).unwrap().get(name, [])
            if not _string_collection(stored) or not isinstance(stored, list):
                msg = f"{key} is not stored as a plain list of strings; inspect `hz system config get {key}`."
                raise HeinzelError(msg)
            ordered = sorted(current) if isinstance(current, set | frozenset) else list(current)
            ordered = [*stored, *ordered]
            changed = list(dict.fromkeys(value for value in [*ordered, *add] if value not in remove))
            self._write(key, changed, scope)
            return ConfigListChange(
                values=tuple(changed),
                added=frozenset(changed) - frozenset(ordered),
                removed=frozenset(ordered) - frozenset(changed),
            )

    def _write(self, key: str, value: object, scope: Scope = "user") -> Path:
        """Validate a value (JSON-compatible, or a pydantic model) for the setting `key` and write it to the file.

        What setup steps call through `ConfigEditor` (ADR 0032); `set` parses text and calls this.

        Raises:
            HeinzelError: If the key is unknown or the value is invalid for it.
        """
        section, name, model = self._locate(key)
        self._writable(section, name, model, scope)
        parsed = self._checked_value(key, section, name, model, value)
        table = {**self._kernel.config.reread().trusted_section(model, section), name: parsed}
        self._validate_together(section, model, table, {name})
        path = self._scope_file(scope)
        document = _load(path)
        _table(document, section)[name] = parsed
        _save(path, document)
        self._told([key])
        return path

    def _checked_value(self, key: str, section: str, name: str, model: type[ModuleSettings], value: object) -> Any:  # noqa: ANN401 - any TOML value
        """`value` as TOML can hold it, refusing null, unknown values and values no longer offered.

        Raises:
            HeinzelError: If the value is null, unknown or no longer offered.
        """
        parsed = _without_none(jsonable(value))
        if parsed is None:
            msg = f"TOML has no null; to let {key} take its default, run `hz system config unset {key}`."
            raise HeinzelError(msg)
        known = model.known_on_write.get(name)
        unknown = known is not None and not (isinstance(parsed, str) and parsed in known)
        if unknown or (isinstance(parsed, str) and parsed in model.refused_on_write.get(name, frozenset())):
            schema: dict[str, Any] = model.model_json_schema()["properties"].get(name, {})
            options = cast("list[dict[str, Any]]", schema.get("anyOf", []))
            nested = next((cast("list[str]", o["enum"]) for o in options if "enum" in o), None)
            choices = cast("list[str]", schema.get("enum")) or nested or []
            offered = f"; one of: {', '.join(choices)}" if choices else ""
            msg = f"Invalid value for {key}: {parsed!r} is {'unknown' if unknown else 'no longer offered'}{offered}.\n"
            raise HeinzelError(msg + self._example(key, section, name, model))
        return parsed if known is None else known[str(parsed)]

    def unset(self, key: str, scope: Scope = "user") -> Path:
        """Remove one setting under the shared configuration lock.

        Raises:
            HeinzelError: If the key is unknown, absent or its configuration lock is unsafe.
        """
        with _serialized(self._scope_file(scope)):
            return self._unset(key, scope)

    def _unset(self, key: str, scope: Scope = "user") -> Path:
        """Remove the setting `key` from the user or project configuration file; its default applies again.

        Raises:
            HeinzelError: If the key is unknown or not set in that file.
        """
        section, name, model = self._locate(key, old=True)
        self._writable(section, name, model)
        path = self._scope_file(scope)
        document = _load(path)
        table = _table(document, section)
        if name not in table:
            msg = f"{key} is not set in {path}"
            raise HeinzelError(msg)
        del table[name]
        _save(path, document)
        self._told([key])
        return path

    def _permitted(self, field: FieldInfo, *, write: bool = False) -> bool:
        metadata = field.json_schema_extra
        if not isinstance(metadata, dict) or not cast("dict[str, object]", metadata).get("x-private"):
            return True
        try:
            identity = self._kernel.resolve(CurrentUser).context()
        except HeinzelError:
            return False
        return ("private:write" if write else "private:read") in identity.permissions

    def _require(self, field: FieldInfo, *, write: bool = False) -> None:
        if not self._permitted(field, write=write):
            msg = "This setting requires an authenticated private API, local CLI or stdio MCP connection"
            raise HeinzelError(msg)

    def _writable(self, section: str, name: str, model: type[ModuleSettings], scope: Scope | None = None) -> None:
        """Refuse a write this caller may not make: a private setting, or a guarded one asked for by a chat's action.

        Every write and removal of a setting passes here, whichever operation it comes from. A new value also names its
        `scope`: a project's file takes only what a project may set, because anything else there is ignored.

        Raises:
            HeinzelError: If the setting can't be written there.
        """
        if scope == "project" and name in model.user_only_fields():
            msg = (
                f"A project's {PROJECT_FILENAME} can't set {section}.{name}, so it would be ignored there. Set it for "
                f"yourself: hz system config set {section}.{name} VALUE"
            )
            raise HeinzelError(msg)
        self._require(model.model_fields[name], write=True)
        check_setting_write(f"{section}.{name}")

    def _locate(self, key: str, *, old: bool = False) -> tuple[str, str, type[ModuleSettings]]:
        """The section, field and model of `key`; with `old`, also a key under a renamed module's old table.

        Raises:
            HeinzelError: If no module has the key, naming the new key when only its old table had it.
        """
        section, _, name = key.rpartition(".")
        renamed = self._kernel.renamed(section)
        for model, candidate in tables_of(self._kernel):  # the models only: a wrong value is corrected here
            if name not in model.model_fields:
                continue
            if candidate == section:
                return section, name, model
            if candidate == renamed:
                if old:  # removing the old key is how it moves (ADR 0051)
                    return section, name, model
                msg = (
                    f"[{section}] is now [{renamed}]: use {renamed}.{name}, e.g. hz system config get {renamed}.{name}"
                )
                raise HeinzelError(msg)
        known = ", ".join(f"{s.section}.{s.key}" for s in self.report().settings)
        msg = f"Unknown setting {key!r}. Known settings: {known}"
        raise HeinzelError(msg)

    def _example(self, key: str, section: str, name: str, model: type[ModuleSettings]) -> str:
        """How to write a value for `key`: what kind of value it takes and a command line that sets one."""
        schema = model.model_json_schema()["properties"].get(name, {})
        value = self._example_value(section, name, model, schema)
        kind = ""  # for a choice the validation message lists them
        if not _choices(schema):
            kinds = {
                "array": "A list, written as a TOML array in single quotes.",
                "object": "A table, written as a TOML inline table in single quotes.",
                "boolean": "true or false.",
                "integer": "A number.",
                "number": "A number.",
            }
            kind = kinds.get(str(schema.get("type")), "Text.")
        text = "VALUE" if value is None else shlex.quote(value if isinstance(value, str) else toml_value(value))
        return f"{kind} For example:".lstrip() + f"\n  hz system config set {key} {text}"

    def _example_value(self, section: str, name: str, model: type[ModuleSettings], schema: dict[str, Any]) -> Any:  # noqa: ANN401 - any TOML value
        """A value `name` accepts: one its field names, a choice, its default or a plain one; None when none is known.

        Never the value in effect: an example is copied into messages and issues.
        """
        field = model.model_fields[name]
        plain = {"array": PLACEHOLDER_LIST, "integer": 1, "number": 1.0, "boolean": True}.get(str(schema.get("type")))
        default = to_jsonable_python(_default(field)) if "Secret" not in str(field.annotation) else None
        for value in (*(field.examples or ()), *_choices(schema), default, plain, "text"):
            refused = model.refused_on_write.get(name, frozenset())
            known = model.known_on_write.get(name)
            if value in (None, "", [], {}) or (isinstance(value, str) and value in refused):
                continue
            if known is not None and value not in known:
                continue
            if name not in _errors(section, model, {name: value}, alone=True):
                return value
        return None

    def _scope_file(self, scope: Scope) -> Path:
        if scope == "user":
            return user_config_dir() / FILENAME
        project = next((f.path for f in self._kernel.config.files if f.scope == "project"), None)
        return project or Path.cwd() / PROJECT_FILENAME

    @staticmethod
    def _file(file: ConfigFile) -> ConfigFileInfo:
        return ConfigFileInfo(scope=file.scope, path=file.path, exists=file.exists)


def _changes(assign: Iterable[str], unset: Iterable[str]) -> list[tuple[str, object | None]]:
    """The keys and parsed values of one batch, None for a removal, each key once.

    Raises:
        HeinzelError: If a change is not KEY=VALUE, a key is named twice, or there is nothing to change.
    """
    pairs: list[tuple[str, object | None]] = []
    for item in assign:
        key, equals, text = item.partition("=")
        if not equals or not key.strip():
            msg = f"Write each change as KEY=VALUE, e.g. hz.log_level=DEBUG; got {item!r}."
            raise HeinzelError(msg)
        pairs.append((key.strip(), _parse_value(text)))
    pairs.extend((key.strip(), None) for key in unset)
    changes: dict[str, object | None] = {}
    for key, value in pairs:
        if key in changes:
            msg = f"{key} more than once in one change; name each setting once."
            raise HeinzelError(msg)
        changes[key] = value
    if not changes:
        msg = "Nothing to change: give at least one KEY=VALUE or a key to unset."
        raise HeinzelError(msg)
    return list(changes.items())


def _string_collection(value: object) -> TypeGuard[list[str] | tuple[str, ...] | set[str] | frozenset[str]]:
    return isinstance(value, list | tuple | set | frozenset) and all(
        isinstance(item, str) for item in cast("Iterable[object]", value)
    )


@contextmanager
def _serialized(path: Path) -> Generator[None]:
    """Serialize writers of the resolved configuration target, retaining dotfile-manager symlink behavior.

    Yields:
        Nothing while this process owns the file's private advisory lock.

    Raises:
        HeinzelError: If the lock cannot be opened as one regular owner-only file.
    """
    target = path.resolve()
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = -1
    try:
        try:
            descriptor = os.open(
                target.with_name(f".{target.name}.lock"),
                os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
            )
            info = os.fstat(descriptor)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
            ):
                msg = (
                    "The configuration lock is not a private regular file; inspect its permissions before trying again."
                )
                raise HeinzelError(msg)
            fcntl.flock(descriptor, fcntl.LOCK_EX)
        except OSError as error:
            msg = (
                f"The configuration could not be locked safely: {error.strerror}. {target.parent} must be a folder you "
                "may write; then try again."
            )
            raise HeinzelError(msg) from error
        yield
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _not_theirs(config: Config, model: type[ModuleSettings], section: str) -> frozenset[str]:
    """The fields the project's file does not decide: what it can't set, and what it sets to an invalid value."""
    invalid = config.refused_in_project(model, section)
    return model.user_only_fields() | {field_name(key.removeprefix(f"{section}.")) for key in invalid}


def _errors(
    section: str, model: type[ModuleSettings], table: dict[str, Any], *, alone: bool = False
) -> dict[str, dict[str, Any]]:
    """The first error of each setting of a table, by its name; `""` for a rule across the settings.

    With `alone` the environment has no say: only the values in `table` count.
    """
    prefix = f"HZ_EXAMPLE_ONLY_{env_prefix(section)}" if alone else env_prefix(section)
    try:
        settings_of(model, table, prefix)
    except ValidationError as exc:
        found: dict[str, dict[str, Any]] = {}
        for error in exc.errors():
            found.setdefault(str(error["loc"][0]) if error["loc"] else "", dict(error))
        return found
    return {}


QUOTED = 4
"""A shorter text says nothing about whoever wrote it, and stands in any sentence."""


def _quotes(said: str, held: object) -> bool:
    """Whether a message holds a text of values that nobody typed just now: one can be a token."""
    if isinstance(held, dict):
        return _quotes(said, list(cast("dict[object, object]", held).values()))
    if isinstance(held, list | tuple):
        return any(_quotes(said, one) for one in cast("list[object]", held))
    return isinstance(held, str) and len(held) >= QUOTED and held in said


def _choices(schema: dict[str, Any]) -> list[Any]:
    """The values a setting's schema lists, also where it may be left out (`anyOf`)."""
    options = [schema, *cast("list[dict[str, Any]]", schema.get("anyOf", []))]
    listed = next((one["enum"] for one in options if "enum" in one), None)
    return [] if listed is None else cast("list[Any]", listed)


def _variables() -> frozenset[str]:
    """The names of the environment variables now, in capitals: pydantic-settings matches them regardless of case."""
    return frozenset(name.upper() for name in os.environ)


def _parse_value(value: str) -> Any:  # noqa: ANN401 - any TOML value
    # tomllib, not tomlkit: tomlkit hands back a plain bool for `true`, which has no `unwrap`.
    try:
        return tomllib.loads(f"value = {value}")["value"]
    except tomllib.TOMLDecodeError:
        return value


def _without_none(value: Any) -> Any:  # noqa: ANN401 - any JSON-compatible value
    """`value` without None in tables and arrays: TOML has no null, an absent key means its default."""
    if isinstance(value, dict):
        return {k: _without_none(v) for k, v in cast("dict[str, Any]", value).items() if v is not None}
    if isinstance(value, list):
        return [_without_none(v) for v in cast("list[object]", value) if v is not None]
    return value


def _save(path: Path, document: tomlkit.TOMLDocument) -> None:
    """Write the file whole or not at all: Ctrl-C or a full disk never leaves half a configuration behind.

    A symlinked file (dotfile managers) is written where the link points, keeping the link and the file's mode.
    """
    target = path.resolve()
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            if target.exists():
                os.fchmod(output.fileno(), stat.S_IMODE(target.stat().st_mode))
            output.write(tomlkit.dumps(document))
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _nest(section: str, table: dict[str, Any]) -> dict[str, Any]:
    data: dict[str, Any] = table
    for part in reversed(section.split(".")):
        data = {part: data}
    return data


def _load(path: Path) -> tomlkit.TOMLDocument:
    try:
        return tomlkit.parse(path.read_text(encoding="utf-8")) if path.exists() else tomlkit.document()
    except ParseError as exc:
        msg = f"{path} is not valid TOML: {exc}"
        raise HeinzelError(msg) from exc


def _table(document: tomlkit.TOMLDocument, section: str) -> Any:  # noqa: ANN401 - a tomlkit table
    table: Any = document
    for part in section.split("."):
        if part not in table:
            table[part] = tomlkit.table()
        table = table[part]
    return table
