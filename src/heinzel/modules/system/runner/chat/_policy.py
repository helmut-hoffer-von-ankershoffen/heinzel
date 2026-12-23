"""What a chat may never do, even with the person's confirmation: install code, or widen what agents may do.

A chat makes confirming easy, so a prompt-injected agent's plausible proposal is one click away. Operations that
install or run code of someone else's choosing, or that change what runs, what agents may use and what a chat may
spend, are refused when the agent proposes them and again at confirm; the person runs them in a terminal, where they
type what they mean (ADR 0045).

The names here refuse early, with a sentence. What holds is checked at the act itself: while a confirmed action runs, or
any operation of a plugin, in their threads too, the configuration writer and the installer ask `setting_refusal`
(`heinzel.services.core._guarded_settings`), so an operation that is not listed can't write a guarded setting or install
code either.
"""

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.services.core._guarded_settings import SettingNames, canonical, limited, setting_refusal

__all__ = [
    "NEVER",
    "NOT_FROM_A_CHAT",
    "SettingNames",
    "guarded_settings",
    "limited",
    "refusal",
    "setting_refusal",
    "written_keys",
]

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
NEVER = frozenset((canonical(module), canonical(operation)) for module, operation in NOT_FROM_A_CHAT)

guarded_settings = SettingNames.of
"""The name under which a chat of an hz that has just replaced its own files asks for them."""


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
