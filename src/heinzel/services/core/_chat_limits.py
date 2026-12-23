"""What an action confirmed in a chat may not do, checked where it would happen, whatever operation asks for it.

A chat refuses the operations it knows to install code or to change a guarded setting. That list goes by name; this one
goes by the act: while a confirmed action runs, the configuration writer and the installer ask here first, so an
operation nobody listed, a plugin's too, can't do it either (ADR 0045).
"""

import contextlib
from collections.abc import Callable, Generator
from contextvars import ContextVar

from heinzel.spec._errors import HeinzelError

_setting_refusal: ContextVar[Callable[[str], str | None] | None] = ContextVar("hz_chat_setting_refusal", default=None)


@contextlib.contextmanager
def confirmed_in_chat(setting_refusal: Callable[[str], str | None]) -> Generator[None]:
    """Scope one action a person confirmed in a chat; `setting_refusal` says why a chat may not write a setting.

    Yields:
        Nothing; the limits end with the scope.
    """
    token = _setting_refusal.set(setting_refusal)
    try:
        yield
    finally:
        _setting_refusal.reset(token)


def check_setting_write(key: str) -> None:
    """Refuse the write of the setting `key` (`section.name`) when a chat's action asks for it and may not.

    Raises:
        HeinzelError: If a confirmed chat action is running and the setting is guarded.
    """
    refusal = _setting_refusal.get()
    if refusal is not None and (reason := refusal(key)) is not None:
        raise HeinzelError(reason)


def check_install() -> None:
    """Refuse to install, update or remove code when a chat's action asks for it.

    Raises:
        HeinzelError: If a confirmed chat action is running.
    """
    if _setting_refusal.get() is not None:
        msg = "A chat can't install, update or remove code; the person can do it in a terminal."
        raise HeinzelError(msg)


__all__ = ["check_install", "check_setting_write", "confirmed_in_chat"]
