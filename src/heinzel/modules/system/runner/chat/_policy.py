"""What a chat may never do, even with the person's confirmation: install code, or widen what agents may do.

A chat makes confirming easy, so a prompt-injected agent's plausible proposal is one click away. Operations that
install or run code of someone else's choosing, or that change what runs, what agents may use and what a chat may
spend, are refused when the agent proposes them and again at confirm; the person runs them in a terminal, where they
type what they mean (ADR 0045).

The names here refuse early, with a sentence. What holds is checked at the act itself: while a confirmed action runs,
the configuration writer and the installer ask `setting_refusal` (`heinzel.services.core._chat_limits`), so an operation
that is not listed, a plugin's too, can't write a guarded setting or install code either.
"""

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import JsonValue

from heinzel import HeinzelError, Kernel
from heinzel.services.core._chat_limits import confirmed_in_chat
from heinzel.services.core._config_problem import tables_of

NOT_FROM_A_CHAT = frozenset(
    {
        ("org", "sync"),
        ("system", "channel"),
        ("system", "keep"),
        ("system", "update"),
        ("team", "adopt"),
        ("team", "join"),
        ("team", "new"),
        ("ui", "install"),
        ("ui", "restart"),
        ("ui", "uninstall"),
        ("system.agent", "install"),
        ("system.agent", "uninstall"),
        ("system.config", "init"),
        ("system.credential", "remove"),
        ("system.credential", "set"),
        ("system.daemon", "install"),
        ("system.daemon", "resume"),
        ("system.daemon", "uninstall"),
        ("system.plugin", "add"),
        ("system.plugin", "add-extra"),
        ("system.plugin", "bind"),
        ("system.plugin", "disable"),
        ("system.plugin", "enable"),
        ("system.plugin", "new"),
        ("system.plugin", "refresh"),
        ("system.plugin", "remove"),
        ("system.plugin", "repair"),
        ("system.plugin", "restore"),
        ("system.plugin", "unbind"),
    }
)
"""Operations that install code, store secrets, schedule runs or write a guarded setting under another name. A new write
an agent head offers is either here or reviewed as harmless in `tests/unit/modules/runner_chat_limits_test.py`."""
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


NEVER = frozenset((canonical(module), canonical(operation)) for module, operation in NOT_FROM_A_CHAT)


@dataclass(frozen=True, slots=True)
class SettingNames:
    """The settings this hz has, and those of them a chat may change, in `canonical` form."""

    known: frozenset[str]
    harmless: frozenset[str]

    @classmethod
    def of(cls, kernel: Kernel) -> "SettingNames":
        """Of every module and plugin installed."""
        known: set[str] = set()
        harmless: set[str] = set()
        for model, section in tables_of(kernel):  # the models only: one wrong value stops no chat
            known |= {canonical(f"{section}.{name}") for name in model.model_fields}
            harmless |= {
                canonical(f"{section}.{name}") for name in frozenset(model.model_fields) - model.user_only_fields()
            }
        return cls(frozenset(known), frozenset(harmless))


guarded_settings = SettingNames.of
"""The name under which a chat of an hz that has just replaced its own files asks for them."""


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


def limited[**P, T](kernel: Kernel, run: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Run what a person confirmed in a chat: whatever it does, it writes no guarded setting and installs nothing."""
    names = SettingNames.of(kernel)
    with confirmed_in_chat(lambda key: setting_refusal(key, names)):
        return run(*args, **kwargs)


def written_keys(arguments: dict[str, JsonValue]) -> list[str]:
    """Every setting a `system config` call names: one key, or a list of keys or of `KEY=VALUE` changes.

    Any argument may name one, but for the new value and the scope.
    """
    entries: list[JsonValue] = []
    for name, value in arguments.items():
        if name not in {"value", "scope"}:
            entries += value if isinstance(value, list) else [value]
    return [entry.partition("=")[0] for entry in entries if isinstance(entry, str)]


def refusal(
    module: str, operation: str, arguments: dict[str, JsonValue], names: SettingNames | None = None
) -> str | None:
    """Why a chat may not run this operation, or None when it may (with the person's confirmation).

    Raises:
        HeinzelError: If it names a setting that no module has: nobody can run that.
    """
    command = f"hz {module.replace('.', ' ')} {operation}"
    if (canonical(module), canonical(operation)) in NEVER:
        return f"`{command}` can't be run from a chat; the person can run it in a terminal."
    if canonical(module) != "system.config":
        return None
    keys = written_keys(arguments)
    if reason := next(filter(None, (setting_refusal(key) for key in keys)), None):
        return reason
    if names is not None and (unknown := [key.strip() for key in keys if canonical(key) not in names.known]):
        msg = f"No module here has the setting {unknown[0]}; `hz system config show` lists them."
        raise HeinzelError(msg)
    return next(filter(None, (setting_refusal(key, names) for key in keys)), None)
