"""When a chat message may go again: an exact completed retry answers from the record; an uncertain one never reruns."""

from heinzel import HeinzelError
from heinzel.modules.system.runner.chat._models import ChatSession


def guard_check_in_retry(chat: ChatSession) -> None:
    """Refuse a new check-in turn while the latest runner message has no recorded answer.

    Raises:
        HeinzelError: If the preceding turn has no saved answer.
    """
    if chat.context is None or chat.context.kind != "check-in":
        return
    user_index = next(
        (index for index in range(len(chat.messages) - 1, -1, -1) if chat.messages[index].role == "user"), None
    )
    if user_index is None:
        return
    last_user = chat.messages[user_index]
    if any(
        found.role == "assistant" and found.request_id == last_user.request_id
        for found in chat.messages[user_index + 1 :]
    ):
        return
    msg = "The previous runner turn has no saved answer, so its outcome may be uncertain. Inspect this chat first."
    raise HeinzelError(msg)


def completed_retry(chat: ChatSession, text: str, request_id: str | None) -> ChatSession | None:
    """Return the saved answer for an exact completed retry; never repeat an uncertain runner turn.

    Raises:
        HeinzelError: If the request id is reused with changed text or an incomplete prior answer.
    """
    check_in = chat.context is not None and chat.context.kind == "check-in"
    prior_index = next(
        (
            index
            for index in range(len(chat.messages) - 1, -1, -1)
            if chat.messages[index].role == "user"
            and (chat.messages[index].request_id == request_id if request_id is not None else check_in)
        ),
        None,
    )
    if prior_index is None:
        return None
    prior = chat.messages[prior_index]
    if prior.text != text:
        if request_id is None:
            return None
        msg = "This chat request id already identifies different message text"
        raise HeinzelError(msg)
    if any(
        found.role == "assistant" and found.request_id == prior.request_id for found in chat.messages[prior_index + 1 :]
    ):
        return chat
    if request_id is None:
        return None
    msg = "This message may have started, so it was not sent again. Inspect the chat before sending a new message."
    raise HeinzelError(msg)


REVIEWS = frozenset(
    {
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
    }
)
"""The operations of `heinzel` a personal chat holds as reviews of their own."""
INTERRUPTED = (
    "This confirmation stopped before its result was saved. The action was not repeated. "
    "Inspect the current state before making a new proposal."
)
_RECORDED = {
    "post-answer": "hz found it among the mails you sent.",
    "queue-agent-notification": "The notification was queued; it was not repeated or confirmed shown.",
    "schedule-control": "The exact schedule change is recorded. It was not run again.",
    "approve-connected-read": "The exact connected read approval is recorded. It was not run again.",
    "approve-connected-read-set": "The exact connected read approval is recorded. It was not run again.",
    "approve-agent-schedule": "The exact agent schedule approval is recorded. It was not run again.",
    "accept-agent-contract": "The exact contract acceptance is recorded. It was not run again.",
    "share-draft-link": "The reviewed document link acknowledgement is recorded.",
}


_TOLD = {
    "run-command": "It runs in the background, and your Heinzel hears what comes out.",
    "approve-model-grant": "The model policy approval was recorded. No model request was started.",
    "approve-connected-read": "The connected read approval was recorded. No requested data was read.",
    "approve-connected-read-set": "The connected read approval was recorded. No requested data was read.",
    "approve-agent-schedule": "The agent schedule approval was recorded. No external access was granted.",
    "accept-agent-contract": "The contract acceptance was recorded. No schedule or access was activated.",
}


def told(module: str, operation: str, value: object) -> str | None:
    """What a confirmed review says in words of its own; None for anything that says what it returned."""
    if module == "heinzel" and operation == "queue-agent-notification":
        if value == "recorded":
            return "The notification was queued; it may be held by local policy and is not confirmed shown."
        return "The notification outcome is uncertain; it was not repeated."
    return _TOLD.get(operation) if module == "heinzel" else None


def recorded(operation: str) -> str:
    """What an interrupted confirmation of `operation` says when its effect turns out to be on record."""
    return _RECORDED.get(operation, "The exact model policy approval is recorded. It was not run again.")
