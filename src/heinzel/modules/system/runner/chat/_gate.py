"""Where a proposal goes: the one place that says what a chat may ask for at all (ADR 0045).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.runner.chat._card",
    "heinzel.modules.system.runner.chat._policy",
]

from dataclasses import replace

from heinzel import ActionGate, HeinzelError, Kernel, ProposedCall
from heinzel.kernel._browser import BROWSER_MODULE
from heinzel.modules.system.runner.chat._card import describe
from heinzel.modules.system.runner.chat._policy import SettingNames, refusal
from heinzel.modules.system.runner.chat._store import BROWSER_COMMITS, ChatStore
from heinzel.spec._errors import PersonOnlyError


class StoreGate(ActionGate):
    """The kernel's `ActionGate`: proposals go into the session's store, nothing runs (ADR 0045)."""

    def __init__(self, store: ChatStore, kernel: Kernel) -> None:
        """Record proposals in `store`; `kernel` names the settings a chat may not change."""
        self._store = store
        self._kernel = kernel

    def propose(self, call: ProposedCall) -> str:
        """Record `call` as pending in its session and return its id.

        Raises:
            PersonOnlyError: If a chat may never run it.
            HeinzelError: If there is no such session, or it has too many proposals.
        """
        chat = self._store.load(call.session)
        if call.module == BROWSER_MODULE and (
            call.operation not in BROWSER_COMMITS or not isinstance(call.arguments.get("expected"), str)
        ):
            # Only the browser's own commit path proposes: an input pinned to the target it described (ADR 0162).
            msg = "A browser proposal must be a commit pinned to its described target"
            raise HeinzelError(msg)
        if call.module == "heinzel" and call.operation in {
            "publish-draft-workflow",
            "share-draft-link",
            "approve-model-grant",
            "accept-agent-contract",
            "execute-captured-write",
            "deliver-channel-item",
            "approve-connected-read",
            "approve-connected-read-set",
            "approve-agent-schedule",
            "queue-agent-notification",
        }:
            msg = "Only the human review surface can stage a model policy approval"
            raise HeinzelError(msg)
        if chat.context is not None and chat.context.kind == "check-in":
            arguments = dict(call.arguments)
            arguments.setdefault("timezone", chat.context.timezone)
            if (
                call.module != "heinzel"
                or call.operation != "propose-check-in"
                or chat.context.timezone is None
                or arguments.get("session_id") != chat.context.ref
                or arguments.get("timezone") != chat.context.timezone
            ):
                msg = "This check-in conversation may only propose its bound five-minute schedule"
                raise HeinzelError(msg)
            if any(
                action.module == "heinzel"
                and action.operation == "propose-check-in"
                and action.status in {"pending", "running"}
                for action in chat.actions
            ):
                msg = "This check-in already has an action awaiting a decision or recovery"
                raise HeinzelError(msg)
            shown = describe(self._kernel, call.module, call.operation, arguments)
            call = replace(call, arguments=arguments, command=shown)
        if reason := refusal(call.module, call.operation, call.arguments, SettingNames.of(self._kernel)):
            raise PersonOnlyError(reason)
        return self._store.propose(call)


__all__ = ["StoreGate"]
