"""The self channel: the bound chat adapter's direct messages to the user, for hz's notices and questions (ADR 0160).

A chat adapter may serve `Chat.notify_self` and `Chat.ask_self` besides, or instead of, `messages` and `post`. When the
user switches it on, hz also sends its notices there and also asks there what a Heinzel asks in the app. It is an extra
place, never a replacement: the app shows everything as before, and nothing sent here is lost from it.

`SelfChat` is hz's own trusted view of that adapter, as `Kernel.ai_models` is for the AI engine: it is not a requester's
handle, and modules never get one. It bounds what goes out (one-line context, at most `SELF_OPTIONS` short options,
text cleaned of control and invisible characters, mention syntax made inert) and checks what comes back: an answer's
option must be one that was offered, and every string is cleaned. What the user wrote is still untrusted input, like
anything typed in a head.

This is the published path of `heinzel.services.session._self_chat` and the same module object: its globals, classes
and patch points are shared, and every class and function keeps this path as its `__module__`.
"""

import sys

from heinzel.services.session import _self_chat

CAPABILITY = _self_chat.CAPABILITY
SelfUse = _self_chat.SelfUse
METHOD = _self_chat.METHOD
MAX_SELF_TEXT = _self_chat.MAX_SELF_TEXT
MAX_ANSWER = _self_chat.MAX_ANSWER
MAX_LEDGER = _self_chat.MAX_LEDGER
MAX_TIMEOUT = _self_chat.MAX_TIMEOUT
NOTIFY_WAIT = _self_chat.NOTIFY_WAIT
INERT_AT = _self_chat.INERT_AT
STATE = _self_chat.STATE
SELF_CONTEXT_LENGTH = _self_chat.SELF_CONTEXT_LENGTH
SELF_OPTION_LENGTH = _self_chat.SELF_OPTION_LENGTH
SELF_OPTIONS = _self_chat.SELF_OPTIONS
Chat = _self_chat.Chat
SelfAnswer = _self_chat.SelfAnswer
SelfMessage = _self_chat.SelfMessage
HeinzelError = _self_chat.HeinzelError
NotSupportedError = _self_chat.NotSupportedError
SelfChat = _self_chat.SelfChat
SelfChatLedger = _self_chat.SelfChatLedger
bounded = _self_chat.bounded
checked_answer = _self_chat.checked_answer
clean_text = _self_chat.clean_text
inert_mentions = _self_chat.inert_mentions
log_event = _self_chat.log_event
logger = _self_chat.logger
process_alive = _self_chat.process_alive
self_context = _self_chat.self_context
self_options = _self_chat.self_options
self_text = _self_chat.self_text
_BUSY = _self_chat._BUSY  # noqa: SLF001 - the historical private name
_BUSY_LOCK = _self_chat._BUSY_LOCK  # noqa: SLF001

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _self_chat
