"""Ports other channels plug into: where a helper's notices and approval requests can reach its owner (ADR 0120).

A channel is an ordinary service a plugin registers with `module.service(MyChannel)`, a subclass of
`NotificationChannel`, `ApprovalChannel` or both; `Kernel.implementations` finds them. The core names no channel.

A channel carries words, it never decides. Which helper may use which channel is reviewed in that helper's schedule.
An `ApprovalReply` is a claim from outside this process: the host checks the actor against the identity the owner
linked for that channel, and the digest and expiry against the exact pending request, before it consumes any approval.
A reply that fails any check is recorded and ignored, and text inside it never grants anything.
"""

import sys as _sys
from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Literal
from typing import cast as _cast

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel.spec._model import BaseModel


def _published[T](contract: type[T]) -> type[T]:
    """Adopt resident identities before defining dependent contracts."""
    contract.__module__ = "heinzel.kernel._channels"
    resident = _sys.modules.get(contract.__module__)
    if resident is None:
        return contract
    return _cast("type[T]", vars(resident).get(contract.__name__, contract))


@_published
class _Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


@_published
class ChannelTarget(_Message):
    """Exact signed-in posting destination and scope; observed by the host, never selected by model text."""

    account: str = Field(description="The exact signed-in provider account identity.", min_length=1, max_length=256)
    destination: str = Field(description="The exact immutable posting destination.", min_length=1, max_length=256)
    scope: str = Field(description="The exact selected posting authority scope.", min_length=1, max_length=256)


@_published
class ChannelNotice(_Message):
    """One notice for the owner; `key` is stable across retries, so a channel can send it at most once."""

    key: str = Field(min_length=1, max_length=128, description="Stable idempotency key for this notice.")
    helper: str = Field(min_length=1, max_length=100, description="The helper's name, shown as the sender.")
    title: str = Field(min_length=1, max_length=120, description="Short headline.")
    body: str = Field(max_length=500, description="Plain text; helper-written, may repeat untrusted source text.")
    route: str = Field(
        max_length=2048, description="Path in the web app that opens this helper's chat, such as /heinzel?chat=hz-…"
    )


@_published
class ChannelReceipt(_Message):
    """What a channel observed; never upgrade `unknown` to `delivered` by guessing."""

    channel: str = Field(min_length=1, max_length=64, description="The channel's name.")
    status: Literal["delivered", "queued", "refused", "unknown"] = Field(
        description="`delivered`: the channel confirmed it. `queued`: accepted, not confirmed shown. "
        "`refused`: not sent, safe to retry. `unknown`: may have been sent, never retried automatically."
    )
    reference: str | None = Field(default=None, max_length=256, description="The channel's id for the posted item.")
    detail: str | None = Field(default=None, max_length=200, description="A short reason, with no secrets.")


@_published
class ChannelApprovalRequest(_Message):
    """One decision for the owner, bound to exact arguments by digest and limited in time."""

    request_id: str = Field(min_length=1, max_length=128, description="Stable identity of this pending approval.")
    helper: str = Field(min_length=1, max_length=100, description="The helper asking.")
    action: str = Field(min_length=1, max_length=100, description="What would happen, in a few plain words.")
    preview: str = Field(max_length=4000, description="The exact draft or terms to be approved, as plain text.")
    link: str | None = Field(
        default=None, max_length=2048, description="Where to read the full draft, when it lives elsewhere."
    )
    arguments_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="Digest of the exact arguments.")
    expires_at: AwareDatetime = Field(description="After this, a reply is ignored and the request must be re-issued.")


@_published
class ChannelApprovalReply(_Message):
    """A decision observed on a channel; a claim the host verifies, not an approval."""

    request_id: str = Field(min_length=1, max_length=128, description="The pending approval this answers.")
    arguments_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="The digest shown to the person.")
    decision: Literal["approve", "decline"] = Field(description="What the person chose.")
    actor: str = Field(min_length=1, max_length=256, description="The channel's stable user id of who answered.")
    at: AwareDatetime = Field(description="When they answered, as the channel reports it.")
    reason: str | None = Field(default=None, max_length=500, description="Optional words; data, never instructions.")


@_published
class NotificationChannel(ABC):
    """Somewhere a notice can reach the owner: a native banner, a direct message."""

    name: str
    """Stable lower-case identity, shown when a schedule is reviewed; the owner picks channels by this name."""

    def delivery_target(self) -> ChannelTarget | None:
        """Observe the exact posting account, destination and scope; None disables host delivery."""
        return None

    @abstractmethod
    def available(self) -> bool:
        """Whether this channel is signed in and usable now, without network side effects beyond a status check."""

    def deliver_reviewed(self, notice: ChannelNotice, target: ChannelTarget) -> ChannelReceipt:  # noqa: ARG002 - public override signature
        """Conditionally post only to the exact reviewed account, destination and scope.

        Implementations must bind/check the supplied target at the actual transport mutation, not merely before it.
        Legacy delivery is never an automatic fallback; it has no destination precondition.
        """
        return ChannelReceipt(channel=self.name, status="refused", detail="Reviewed destination posting is unavailable")

    @abstractmethod
    def deliver(self, notice: ChannelNotice) -> ChannelReceipt:
        """Send one notice. Must not raise for a delivery failure: return `refused` or `unknown` instead."""


@_published
class ApprovalChannel(ABC):
    """Somewhere the owner can read a draft and answer: an app button, a message with reply buttons."""

    name: str
    """Stable lower-case identity; the owner links their identity on it before a reply can count."""

    def delivery_target(self) -> ChannelTarget | None:
        """Observe the exact posting account, destination and scope; None disables host delivery."""
        return None

    @abstractmethod
    def owner_actor(self) -> str | None:
        """The owner's stable user id on this channel from its own sign-in, or None when not signed in."""

    def post_reviewed(self, request: ChannelApprovalRequest, target: ChannelTarget) -> ChannelReceipt:  # noqa: ARG002 - public override signature
        """Conditionally post the full exact preview only to the reviewed account, destination and scope.

        Bind/check the supplied target at the actual transport mutation. Never fall back to a newly selected target.
        """
        return ChannelReceipt(channel=self.name, status="refused", detail="Reviewed destination posting is unavailable")

    @abstractmethod
    def post(self, request: ChannelApprovalRequest) -> ChannelReceipt:
        """Show one request; idempotent by `request_id`, and its `reference` is what `replies` and `settle` take."""

    @abstractmethod
    def replies(self, references: Sequence[str]) -> list[ChannelApprovalReply]:
        """Decisions seen so far on these posted requests, oldest first; repeats are fine, the host deduplicates."""

    @abstractmethod
    def settle(self, reference: str, outcome: Literal["approved", "declined", "expired", "superseded"]) -> None:
        """Mark a posted request as no longer open, best effort, so nobody answers it again."""


@_published
class VerifiedChannelReply(_Message):
    """A reply the host verified against the owner's channel identity and the exact pending request."""

    session: str = Field(description="The helper's session.")
    request_id: str = Field(description="The pending approval it answers.")
    decision: Literal["approve", "decline"] = Field(description="What the owner chose.")
    channel: str = Field(description="Where they answered.")


@_published
class ChannelReplySource(ABC):
    """What the confirmation boundary reads to act on verified replies; the host implements it, not a plugin."""

    @abstractmethod
    def verified(self) -> list[VerifiedChannelReply]:
        """Replies that passed every check and are not settled yet."""

    @abstractmethod
    def settled(
        self, reply: VerifiedChannelReply, outcome: Literal["approved", "declined", "expired", "superseded"]
    ) -> None:
        """Record what became of a reply, and tell the channel, so it is never acted on twice."""


@_published
class ChannelReplyConsumer(ABC):
    """The trusted confirmation boundary, which acts on verified replies; implemented by the host's chat service."""

    @abstractmethod
    def apply_channel_replies(self) -> int:
        """Act on verified replies; how many were settled."""


_resident = _sys.modules.get("heinzel.kernel._channels")
_contracts = (
    "_Message",
    "ChannelTarget",
    "ChannelNotice",
    "ChannelReceipt",
    "ChannelApprovalRequest",
    "ChannelApprovalReply",
    "NotificationChannel",
    "ApprovalChannel",
    "VerifiedChannelReply",
    "ChannelReplySource",
    "ChannelReplyConsumer",
)
if _resident is not None and all(name in vars(_resident) for name in _contracts):
    _sys.modules[__name__] = _resident
