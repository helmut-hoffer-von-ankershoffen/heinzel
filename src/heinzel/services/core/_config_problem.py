"""What a person reads about an invalid setting: which one, where it is set and what to do, never its value.

What is told of a refused value is in `_refused_value`. No hz command is named for an invalid `[hz]` setting: then none
works (exit 78).
"""

import os
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Protocol

from pydantic import ValidationError
from pydantic_settings import SettingsError

from heinzel.services.core._config import Config, env_prefix
from heinzel.services.core._error_kind import broke
from heinzel.services.core._refused_value import without_value
from heinzel.services.core._settings import Settings
from heinzel.spec._capability_bindings import CAPABILITIES_SECTION, CapabilitySettings
from heinzel.spec._config import KERNEL_SECTION, ModuleSettings
from heinzel.spec._errors import HeinzelError
from heinzel.spec._lets import SettingsLet

type Tables = Iterable[tuple[type[ModuleSettings], str]]
"""Settings models with the table of a configuration file each is read from."""
AT_START: Tables = ((Settings, KERNEL_SECTION), (CapabilitySettings, CAPABILITIES_SECTION))
NO_START = "hz can't start until this is solved."


class _Record(Protocol):
    @property
    def qualname(self) -> str: ...


class HasSettings(Protocol):
    """A kernel, as far as its modules' settings models go."""

    def lets(self, kind: type[SettingsLet]) -> Sequence[tuple[_Record, SettingsLet]]:
        """Each module with the settings it declares."""
        ...


def tables_of(kernel: HasSettings) -> list[tuple[type[ModuleSettings], str]]:
    """Every settings model of a kernel with its table, without reading a value: one can be wrong."""
    return [*AT_START, *((let.model, record.qualname) for record, let in kernel.lets(SettingsLet))]


def user_only(model: type[ModuleSettings]) -> frozenset[str]:
    """The fields of `model` that only the person's own files and the environment set.

    An hz up to 0.9.98 that has replaced its files keeps its settings models until it restarts: they name these fields
    themselves, and can't be asked for them.
    """
    asked = getattr(model, "user_only_fields", None)
    return model.ignored_in_project if asked is None else asked()


def at_start(problem: Exception, environment: Mapping[str, str] = os.environ) -> tuple[str, str]:
    """What stops hz itself, and what to do. A file that can't be read or parsed says both in its own message."""
    if (found := of_setting(problem, AT_START, environment)) is not None:
        return found[0], f"{found[1]} {NO_START}".lstrip()
    if isinstance(problem, ValidationError):
        variables = [one for model, section in AT_START for one in _variables(model, section, environment)]
        return without_values(problem), f"{_places(_config(), variables)} {NO_START}".lstrip()
    return str(problem), NO_START


def of_setting(
    problem: BaseException, tables: Tables, environment: Mapping[str, str] = os.environ
) -> tuple[str, str] | None:
    """What is wrong with a setting of `tables`, and what to do; None when the problem is no setting's."""
    if isinstance(problem, SettingsError):
        return _unread_variable(problem, tables, environment)
    if not isinstance(problem, ValidationError):
        return None
    names = dict.fromkeys(str(error["loc"][0]) for error in problem.errors() if error["loc"])
    for model, section in tables:
        if model.__name__ != problem.title or not set(names) <= set(model.model_fields):
            continue
        errors, config = without_value(problem, model.model_fields).errors(), _config()
        if not names:
            return f"{section}: {errors[0]['msg']}", _whole(config, section, _variables(model, section, environment))
        said = [f"{section}.{error['loc'][0]}: {error['msg']}" for error in errors if error["loc"]]
        steps = [_step(config, section, name, environment, user_only(model)) for name in names]
        return "; ".join(dict.fromkeys(said)), " ".join(dict.fromkeys(steps))
    return None


def sentence(problem: BaseException, kernel: HasSettings) -> str | None:
    """`of_setting` for a kernel's settings, in one text."""
    told = of_setting(problem, tables_of(kernel))
    return None if told is None else f"{told[0]}. {told[1]}"


def wrong(problem: BaseException, kernel: HasSettings) -> str:
    """What is wrong, for a row that has its own way out: `sentence` without where the setting stands."""
    told = of_setting(problem, tables_of(kernel))
    return in_words(problem, kernel) if told is None else told[0]


def in_words(problem: BaseException, kernel: HasSettings) -> str:
    """One line about any problem, for a message or a row: `sentence`, else its kind and what is nobody's words."""
    if (told := sentence(problem, kernel)) is not None:
        return told
    return without_values(problem) if isinstance(problem, ValidationError) else broke(problem)


def without_values(problem: ValidationError) -> str:
    """What doesn't fit where, in one line, without the input pydantic quotes: a file or an answer can hold anything."""
    errors = without_value(problem).errors()
    said = [f"{error['loc'][0]}: {error['msg']}" if error["loc"] else error["msg"] for error in errors]
    return f"{problem.title}: {'; '.join(dict.fromkeys(said))}"


def _unread_variable(problem: SettingsError, tables: Tables, environment: Mapping[str, str]) -> tuple[str, str] | None:
    """A variable for a list or a table that holds no JSON: pydantic names the field, not the variable."""
    named = re.search(r'field "(\w+)"', str(problem))
    present = {key.upper() for key in environment}
    for model, section in tables:
        if named is not None and named[1] in model.model_fields:
            variable = f"{env_prefix(section)}{named[1]}".upper()
            if variable in present:
                wrong = f"{section}.{named[1]}: the environment variable {variable} holds no JSON"
                return wrong, f"Correct it, or run `unset {variable}`."
    return None


def _config() -> Config:
    try:
        return Config.load()
    except HeinzelError:
        return Config.empty()


def _step(config: Config, section: str, name: str, environment: Mapping[str, str], user_only: frozenset[str]) -> str:
    """Where a setting gets its value from: a variable wins over the files, the last file over the others.

    A project's file never sets a `user_only` one, so it is not the place to correct it.
    """
    variable = f"{env_prefix(section)}{name}".upper()
    if any(key.upper() == variable for key in environment):
        return f"The environment variable {variable} sets it: correct it, or run `unset {variable}`."
    for file, content in reversed(config.layers):
        if file.scope == "project" and name in user_only:
            continue
        table = Config(files=(), data=content).section(section)
        if key := next((key for key in table if key.replace("-", "_") == name), None):
            return f"Correct or delete {key} under [{section}] in {file.path}."
    return _places(config) or _asking(section)


def _whole(config: Config, section: str, variables: Sequence[str]) -> str:
    """Where a table is set whose values only together are wrong."""
    files = [str(file.path) for file, content in config.layers if Config(files=(), data=content).section(section)]
    places = ", ".join([*files, *variables])
    return f"Look at [{section}] in: {places}." if places else _places(config) or _asking(section)


def _variables(model: type[ModuleSettings], section: str, environment: Mapping[str, str]) -> list[str]:
    """The variables that set a setting of `model`; most `HZ_*` ones of a process set something else."""
    known = {f"{env_prefix(section)}{name}".upper() for name in model.model_fields}
    return sorted(key for key in environment if key.upper() in known)


def _places(config: Config, variables: Sequence[str] = ()) -> str:
    """The files, and those of the variables that may be it, when nobody can say which one."""
    places = [*(str(file.path) for file, _ in config.layers), *variables]
    return f"Look in: {', '.join(places)}." if places else ""


def _asking(section: str) -> str:
    """No file sets it, so an answer or a test does: hz can say where, except about what it needs itself to start."""
    needed = {section for _, section in AT_START}
    return "" if section in needed else "`hz system config show` lists where it comes from."
