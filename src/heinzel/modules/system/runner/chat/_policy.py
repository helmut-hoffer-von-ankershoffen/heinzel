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

from pydantic import JsonValue

from heinzel import Kernel
from heinzel.services.core._chat_limits import confirmed_in_chat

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
"""Settings a chat may not change, by any operation: what runs, where it comes from, with which tools,
bindings and caps. Besides these, every setting a project `hz.toml` may not set (`ignored_in_project`, in any module,
plugins' too) is guarded: what a repository someone else controls may not decide, an agent may not either."""


def guarded_settings(kernel: Kernel) -> frozenset[str]:
    """`section.key` of every setting a project file may not set, in every module's settings."""
    return frozenset(
        f"{section}.{name}" for section, settings in kernel.settings_of() for name in type(settings).ignored_in_project
    )


def setting_refusal(key: str, guarded: frozenset[str] = frozenset()) -> str | None:
    """Why a chat may not write or remove the setting `key`, or None when it may."""
    normalized = key.strip().lower().replace("-", "_")
    if normalized.startswith(GUARDED_SETTINGS) or normalized in guarded:
        return (
            f"The setting {key.strip()} decides what runs, where it comes from, what it may spend or who you are, so a "
            "chat can't change it; the person can change it in a terminal with `hz system config set` or `unset`."
        )
    return None


def limited[**P, T](kernel: Kernel, run: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Run what a person confirmed in a chat: whatever it does, it writes no guarded setting and installs nothing."""
    guarded = guarded_settings(kernel)
    with confirmed_in_chat(lambda key: setting_refusal(key, guarded)):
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
    module: str, operation: str, arguments: dict[str, JsonValue], guarded: frozenset[str] = frozenset()
) -> str | None:
    """Why a chat may not run this operation, or None when it may (with the person's confirmation)."""
    command = f"hz {module.replace('.', ' ')} {operation}"
    if (module, operation) in NOT_FROM_A_CHAT:
        return f"`{command}` can't be run from a chat; the person can run it in a terminal."
    if module == "system.config":
        return next(filter(None, (setting_refusal(key, guarded) for key in written_keys(arguments))), None)
    return None
