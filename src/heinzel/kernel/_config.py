"""Layered configuration: TOML files from several scopes, overridden by environment variables (published path).

The precedence and the file locations are described in `heinzel.services.core._config`, which loads them; the
declarations (`ConfigFile`, `ModuleSettings`, `ConfigListChange`) live in `heinzel.spec._config`. This module re-exports
both under the names it always had: every class keeps it as its `__module__`, and the loader looks up `config_files`,
`user_config_dir` and `platformdirs` here at call time, so setting one here (a test's `monkeypatch`) still applies.
"""

import platformdirs

from heinzel.services.core._config import (
    Config,
    ConfigEditor,
    as_table,
    config_file_stamp,
    config_files,
    env_prefix,
    field_name,
    merge_tables,
    toml_key,
    toml_value,
    user_config_dir,
)
from heinzel.spec._config import (
    APP_NAME,
    FILENAME,
    KERNEL_SECTION,
    PROJECT_FILENAME,
    ConfigFile,
    ConfigListChange,
    ModuleSettings,
    Scope,
    SectionSource,
    WritableScope,
    section_values,
)
from heinzel.spec._errors import HeinzelError

# The private names this module had before the move.
_section = section_values
_SectionSource = SectionSource
_field = field_name
_table = as_table
_merge = merge_tables
_toml_key = toml_key

__all__ = [
    "APP_NAME",
    "FILENAME",
    "KERNEL_SECTION",
    "PROJECT_FILENAME",
    "Config",
    "ConfigEditor",
    "ConfigFile",
    "ConfigListChange",
    "HeinzelError",
    "ModuleSettings",
    "Scope",
    "WritableScope",
    "_SectionSource",
    "config_file_stamp",
    "config_files",
    "env_prefix",
    "platformdirs",
    "toml_value",
    "user_config_dir",
]
