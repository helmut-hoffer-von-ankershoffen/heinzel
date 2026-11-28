"""The release side of an automatic update: whether the announced tags still hold, and the operation that installs.

`Schedule` asks these through its own methods (`_tag_moved`, `_plugin_tag_moved`, `_update`), which tests replace.
"""

import logging
from collections.abc import Callable
from typing import Any

from heinzel.kernel import CurrentUser, OperationLet, PluginReleases, ReleaseSource
from heinzel.modules.system.updater._schedule_kernel import UpdateKernel
from heinzel.modules.system.updater._schedule_plan import TIMEOUT, UPDATE_MODULE, UPDATE_OPERATION, failure_message

log = logging.getLogger("heinzel.heads.web._auto_update")
"""The logger the web head's updater always had, shared with `_schedule`."""


def core_tag_moved(
    kernel: UpdateKernel, news: dict[str, Any], version: str, from_tag: Callable[[], bool]
) -> str | None:
    """Why hz's tag can't be trusted now: it names another commit than when announced, or can't be asked."""
    core, commit = news["core"], news["commit"]
    if core is None or commit is None or not from_tag():  # from PyPI: no tag, GitHub isn't asked
        return None
    try:
        now = kernel.resolve(ReleaseSource).release_facts(core, TIMEOUT).commit
    except Exception as exc:  # noqa: BLE001 - offline: not now, and say so
        log.info("automatic update: the tag of hz %s couldn't be asked: %s", core, exc)
        return failure_message(version)
    if now == commit:
        return None
    return (
        f"The tag of hz {core} names another commit than when it was announced, so nothing was installed and "
        f"hz {version} keeps running. It will look again in 6 hours."
    )


def plugin_tag_moved(kernel: UpdateKernel, news: dict[str, Any], version: str) -> str | None:
    """Why a tagged plugin can't be trusted now: its tag names another commit than when announced, or is unasked."""
    commits: dict[str, str] = news.get("plugin_commits") or {}
    for name, commit in commits.items():
        plugin = news["plugins"][name]
        try:
            now = kernel.resolve(PluginReleases).tag_commit(name, plugin, TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - offline: not now, and say so
            log.info("automatic update: the tag of %s %s couldn't be asked: %s", name, plugin, exc)
            return failure_message(version)
        if now != commit:
            return (
                f"The tag of {name} {plugin} names another commit than when it was announced, so nothing was "
                f"installed and hz {version} keeps running. It will look again in 6 hours."
            )
    return None


def run_update(kernel: UpdateKernel, news: dict[str, Any]) -> object:
    """Install exactly the announced versions with `system.update`, as the daemon.

    Raises:
        RuntimeError: If the system module is off.
    """
    plugins = [f"{name}=={version}" for name, version in news["plugins"].items()]
    tagged: dict[str, str] = news.get("plugin_commits") or {}
    commits = [f"{name}@{commit}" for name, commit in tagged.items()]
    for record, operation in kernel.lets(OperationLet):
        if record.qualname == UPDATE_MODULE and operation.name == UPDATE_OPERATION:
            with kernel.resolve(CurrentUser).local("daemon"):
                return kernel.invoke(
                    operation, core=news["core"], plugins=plugins, commit=news["commit"], plugin_commits=commits
                )
    msg = "The system module is off, so hz can't update itself."
    raise RuntimeError(msg)
