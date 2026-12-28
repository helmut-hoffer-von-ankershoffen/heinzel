"""The mechanical part of docs/dev/SETTINGS_UX.md, for every setting of the kernel and the first-party plugins.

What Settings in the web app shows comes from each setting's JSON Schema: its title is the label, its description the
line of help, and its type, `enum`, `format` and `x-` keys pick the control. So a setting the schema says too little
about ends up as a text field nobody wants to type into; these tests keep the schema telling enough.
"""

import re
from functools import cache
from typing import Any

import pytest

from heinzel import Config, CurrentUser, Kernel, ModuleSettings, OptionsLet, Settings, SettingsLet
from heinzel.kernel import discover
from heinzel.kernel._bindings import CapabilitySettings
from heinzel.modules.system.config import ConfigService, SettingInfo

pytestmark = pytest.mark.unit

MARKUP = re.compile(r"`|\bADR\b|\[[a-z_]+(\.[a-z_]+)*\]|\{ *[a-z_]+ *=|= *\[")
"""Backticks, ADR numbers and TOML (`[org]`, `{ name = ...}`, `= [9, 18]`): fine in docs, noise in Settings."""

JARGON = re.compile(r"\b(Dirs?|Usd|Ui|Api|Url|Gh|Gws|Acli|Max|Min|Num|Cfg)\b")
"""What pydantic makes of a field name without a title: `Data Dir`, `Ask Max Usd`."""


RECORDS = discover(plugins=False)[0]
"""The built-in modules and the first-party plugins; importing them reads no configuration."""

MODELS: list[tuple[str, type[ModuleSettings]]] = [
    ("hz", Settings),
    ("capabilities", CapabilitySettings),
    *((r.qualname, let.model) for r in RECORDS for let in r.module.lets if isinstance(let, SettingsLet)),
]
KEYS = [f"{section}.{key}" for section, model in MODELS for key in model.model_fields]

UNITS = {"seconds", "minutes", "hours", "days", "weeks", "usd", "per hour", "hour-of-day"}
FORMATS = {"iana-timezone", "path", "duration", "uri", "email", "password"}
"""The vocabulary docs/dev/SETTINGS_UX.md documents and the web app reads."""


@cache
def _report() -> dict[str, SettingInfo]:
    """Every setting as the config report has it; built inside a test, so after the isolation of HZ_* variables."""
    kernel = Kernel(Config.empty().settings(Settings, "hz"), RECORDS, config=Config.empty())
    with kernel.resolve(CurrentUser).local("cli"):
        return {f"{s.section}.{s.key}": s for s in ConfigService(kernel).report().settings}


@pytest.fixture(params=KEYS)
def setting(request: pytest.FixtureRequest) -> SettingInfo:
    return _report()[request.param]


def _branches(schema: dict[str, Any]) -> list[dict[str, Any]]:
    """The schema and, for `X | None`, the schema of X: where a type, format or enum may be."""
    inner = [b for b in schema.get("anyOf", []) if isinstance(b, dict) and b.get("type") != "null"]
    return [schema, *inner]


def _has(schema: dict[str, Any], key: str, value: object = None) -> bool:
    return any(key in b and (value is None or b[key] == value) for b in _branches(schema))


def test_first_party_plugins_are_covered():
    sections = {key.rpartition(".")[0] for key in KEYS}
    assert {"hz", "org", "system.notify"} <= sections
    assert set(KEYS) == set(_report())


def test_every_setting_has_a_schema_a_plain_title_and_a_plain_description(setting):
    schema = setting.json_schema
    assert schema is not None, "no JSON Schema: Settings can only offer a text field"
    if schema.get("deprecated"):
        assert setting.description.startswith("Deprecated"), "say so first; Settings hides it"
        return
    title = schema.get("title", "")
    assert not JARGON.search(title), "give it a title=, the label Settings shows, in words"
    if "_" in setting.key:
        assert title != setting.key.replace("_", " ").title(), "give it a title=, in sentence case"
    assert setting.description.endswith("."), "a sentence"
    assert not MARKUP.search(setting.description), "plain words: no backticks, ADR numbers or TOML"
    assert len(setting.description) <= 320, "one or two sentences; the reference docs have room for more"


def test_default_text_does_not_expose_raw_toml_section_markers(setting):
    default = (setting.json_schema or {}).get("default")
    if isinstance(default, str):
        assert not re.search(r"\[[a-z_]+(\.[a-z_]+)*\]", default), "use the Settings page name, not a TOML table"


def test_known_values_are_in_the_schema_not_only_in_the_prose(setting):
    """A setting whose values are known offers them as choices: a Literal, `enum` or an `x-options` source."""
    schema = setting.json_schema or {}
    if re.search(r"\bone of\b", setting.description, re.IGNORECASE):
        assert _has(schema, "enum") or _has(schema, "x-options"), "known values belong in the schema"


FREE_TEXT = {
    "system.place.workspace": "a town the person types, or a point; no list of towns could stand in a menu",
    "ai.access.gateway_env": "names of environment variables on this machine",
    "ai.access.gateway_hosts": "the company gateway's hosts",
    "ai.access.gateway_models": "what the company gateway offers when it can't say",
    "ai.access.gateway_sign_in": "a command line",
    "ai.access.gateway_status_command": "a command line",
    "ai.access.gateway_summary": "copy the person writes",
    "ai.access.gateway_test_command": "a command line",
    "ai.access.gateway_title": "copy the person writes",
    "hz.api_allowed_hosts": "host names nobody can list",
    "hz.ui_allowed_origins": "addresses nobody can list",
    "org.github": "a person's account",
    "org.handle": "a person's handle",
    "org.name": "a person's name",
    "suggest.project": "a project's name in the person's own tracker; no tracker lists its projects to hz",
    "system.plugin.catalog_feed": "an address",
    "system.plugin.catalog_sources": "addresses",
    "system.runner.claude_executable": "a name on PATH or a path",
    "system.runner.codex_executable": "a name on PATH or a path",
    "system.runner.codex_model": "no maintained list of Codex models in the code yet",
    "system.runner.command": "a command line",
    "system.runner.command_draft_key": "a key of the person's own runner",
    "system.runner.command_env": "names of environment variables on this machine",
    "system.runner.command_read_only_tools": "the tools of the person's own runner",
    "system.state.personal": "an address or a path",
    "team.name": "the team's own name",
    "team.repository": "an address",
    "team.short_name": "the team's own name; a suggestion is shown",
    "tracker.projects": "projects' names in the person's own tracker; no tracker lists its projects to hz",
}
"""Text settings that stay free text, each with why: no list exists that their values could come from (hlhg)."""

LOOKUPS = {let.name for r in RECORDS for let in r.module.lets if isinstance(let, OptionsLet)}


def _words(schema: dict[str, Any]) -> bool:
    """Whether the setting is a word or a list of words: what a person would otherwise type."""
    for branch in _branches(schema):
        if branch.get("type") == "string":
            return True
        if branch.get("type") == "array" and branch.get("items", {}).get("type") == "string":
            return True
    return False


def _chosen(schema: dict[str, Any]) -> bool:
    """Whether the schema says enough for a control other than text: values, a format or a secret."""
    items = [b.get("items", {}) for b in _branches(schema)]
    return any(
        key in branch
        for branch in [*_branches(schema), *items]
        for key in ("enum", "x-options", "x-feature-catalog", "format", "writeOnly")
    )


def test_every_word_setting_offers_its_values_or_says_why_it_cannot(setting):
    """Never make people type what can be chosen (docs/dev/SETTINGS_UX.md): a new text setting fails until decided."""
    schema = setting.json_schema or {}
    key = f"{setting.section}.{setting.key}"
    if schema.get("deprecated") or schema.get("x-hidden") or not _words(schema):
        return
    if key in FREE_TEXT:
        assert not _chosen(schema), f"{key} offers choices now: take it off FREE_TEXT"
        return
    assert _chosen(schema), f"{key}: declare x-options, enum or a format, or add it to FREE_TEXT with a reason"


def test_free_text_names_only_settings_that_exist():
    assert set(FREE_TEXT) <= set(KEYS)


def test_a_looked_up_setting_has_a_lookup_and_a_lookup_has_its_setting(setting):
    schema = setting.json_schema or {}
    key = f"{setting.section}.{setting.key}"
    if _has(schema, "x-options") and any(b.get("x-options", {}).get("source") == "provider" for b in _branches(schema)):
        assert key in LOOKUPS, f"{key} says its values are looked up: register module.options({key!r})"


def test_every_lookup_names_a_setting():
    assert set(KEYS) >= LOOKUPS, "module.options names a setting that does not exist"


def test_the_name_and_the_schema_agree_on_what_kind_of_value_it_is(setting):
    """Time zones get a picker, paths a Show in Finder, secrets never a text box, amounts a unit."""
    schema = setting.json_schema or {}
    if schema.get("deprecated"):
        return
    key = setting.key
    if re.search(r"time_?zone", key):
        assert _has(schema, "format", "iana-timezone")
    if re.search(r"_dirs?$|_path$|^checkout$", key):
        items = schema.get("items", {})
        assert _has(schema, "format", "path") or items.get("format") == "path"
    if re.search(r"token|password|secret", key):
        assert _has(schema, "writeOnly", value=True), "a secret: SecretStr"
    for pattern, unit in ((r"timeout|_seconds$", "seconds"), (r"_usd$", "usd"), (r"_days$", "days")):
        if re.search(pattern, key):
            assert schema.get("x-unit") == unit, f"say what the number counts: x-unit {unit}"


def test_choices_have_a_label_each_and_units_and_formats_are_known(setting):
    schema = setting.json_schema or {}
    labels = schema.get("x-labels")
    if labels is not None:
        enum = next(b["enum"] for b in _branches(schema) if "enum" in b)
        assert set(labels) == set(enum), "x-labels names exactly the choices"
    if "x-unit" in schema:
        assert schema["x-unit"] in UNITS
    for branch in [*_branches(schema), schema.get("items", {})]:
        if "format" in branch:
            assert branch["format"] in FORMATS


@pytest.mark.parametrize("key", ["name", "volume", "follow_theme", "mute_in_meetings", "duck_while_typing"])
def test_custom_sound_controls_do_not_also_get_generic_setting_rows(key):
    assert _report()[f"system.sound.{key}"].json_schema["x-hidden"] is True
