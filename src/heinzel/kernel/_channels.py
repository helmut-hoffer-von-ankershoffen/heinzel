"""Published compatibility path for channel contracts (ADR 0120)."""

import sys

from heinzel.spec import _channels as _implementation
from heinzel.spec._channels import (
    ApprovalChannel,
    ChannelApprovalReply,
    ChannelApprovalRequest,
    ChannelNotice,
    ChannelReceipt,
    ChannelReplyConsumer,
    ChannelReplySource,
    ChannelTarget,
    NotificationChannel,
    VerifiedChannelReply,
)

__all__ = [
    "ApprovalChannel",
    "ChannelApprovalReply",
    "ChannelApprovalRequest",
    "ChannelNotice",
    "ChannelReceipt",
    "ChannelReplyConsumer",
    "ChannelReplySource",
    "ChannelTarget",
    "NotificationChannel",
    "VerifiedChannelReply",
]

_Message = getattr(_implementation, "_Message")  # noqa: B009 - historical private Pydantic base
_implementation.__name__ = __name__
sys.modules[__name__] = _implementation
