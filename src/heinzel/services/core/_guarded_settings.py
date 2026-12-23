"""The settings a chat may not change, and the limits its actions run under (ADR 0045).

What the person confirmed is held to them, whatever module it is of, and so is every operation of a plugin that runs
without asking: one marked `direct`, once the owner allowed it, and one that says it only reads. Core's own direct
writes are not: each is reviewed in `tests/unit/modules/runner_chat_limits_test.py`, and some write one guarded setting
on purpose.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any

from pydantic_core import to_jsonable_python

from heinzel.services.core._chat_limits import confirmed_in_chat
from heinzel.services.core._config_problem import HasSettings, tables_of

GUARDED_SETTINGS = (
    "hz.",
    "capabilities.",
    "system.runner.",
    "system.credential.",
    "system.daemon.",
    "heinzel.",
    "workflow.",
    "team.",
    "system.agent.",
    "system.changelog.",
    "system.plugin.",
)
"""Settings a chat may not change, by any operation: what runs, where it comes from, with which tools, bindings, caps.
Of the others it may change only what a project `hz.toml` may (`allowed_in_project`, plugins' too): what a repository
someone else controls may not decide, an agent may not either, and what nobody said anything about counts as that."""


def canonical(name: str) -> str:
    """The one form modules, operations and settings are compared in: names differ in dash, underscore and case."""
    return name.strip().lower().replace("-", "_")


@dataclass(frozen=True, slots=True)
class SettingNames:
    """The settings this hz has, and those of them a chat may change, in `canonical` form."""

    known: frozenset[str]
    harmless: frozenset[str]

    @classmethod
    def of(cls, kernel: HasSettings) -> "SettingNames":
        """Of every module and plugin installed."""
        known: set[str] = set()
        harmless: set[str] = set()
        for model, section in tables_of(kernel):  # the models only: one wrong value stops no chat
            known |= {canonical(f"{section}.{name}") for name in model.model_fields}
            harmless |= {
                canonical(f"{section}.{name}") for name in frozenset(model.model_fields) - model.user_only_fields()
            }
        return cls(frozenset(known), frozenset(harmless))


def setting_refusal(key: str, names: SettingNames | None = None) -> str | None:
    """Why a chat may not write or remove the setting `key`, or None when it may."""
    name = canonical(key)
    if name.startswith(GUARDED_SETTINGS) or (names is not None and name not in names.harmless):
        return (
            f"The setting {key.strip()} decides what runs, where it comes from, what it may spend or who you are, so a "
            "chat can't change it; the person can change it in a terminal with `hz system config set KEY VALUE` or "
            "`hz system config unset KEY`."
        )
    return None


def chat_limits(kernel: HasSettings) -> AbstractContextManager[None]:
    """While this is open, what runs, in the threads it starts too, writes no guarded setting and installs nothing."""
    return confirmed_in_chat(lambda key: setting_refusal(key, SettingNames.of(kernel)))


def limited[**P](kernel: HasSettings, run: Callable[P, object], *args: P.args, **kwargs: P.kwargs) -> Any:  # noqa: ANN401 - JSON
    """What `run`, confirmed in a chat, returns as plain JSON data; both, the call and its answer, under the limits.

    An operation may yield its answer, or work it out only while it is written down.
    """
    with chat_limits(kernel):
        return to_jsonable_python(run(*args, **kwargs), fallback=str)


__all__ = ["GUARDED_SETTINGS", "SettingNames", "canonical", "chat_limits", "limited", "setting_refusal"]
