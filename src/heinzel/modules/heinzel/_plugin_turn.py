"""hz's side of a turn on a plugin's model: a Pydantic AI capability, never a wrapper around the model (ADR 0159).

The plugin built a plain `pydantic_ai.models.Model`; hz's engine runs it with Pydantic AI's own `Agent`. This
capability hooks each model request: before it, it checks (off the event loop, without calling the plugin) that what
hz owns still holds: the owner, the access, the chosen model and effort, the budget mode and the plugin's version.
It adds the chosen effort in the model's own style and hz's output cap. After a response it records the tokens the
model reported, with dollars when the plugin says whose list prices hold; a usage log that fails is logged, never a
failed answer. Where a key pays, a request is written down before it is sent, as the most it can cost (`_key_limit`).
A failure becomes a clean `PluginModelError` that never repeats a provider's response body, an exception's text or a
header.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._model_versions",
]

import asyncio
import logging
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic_ai import ModelRequestContext, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.capabilities.abstract import WrapModelRequestHandler
from pydantic_ai.exceptions import (
    AgentRunError,
    ConcurrencyLimitExceeded,
    ModelAPIError,
    ModelConnectionError,
    ModelHTTPError,
    UsageLimitExceeded,
)
from pydantic_ai.messages import BinaryContent, FileUrl, ImageUrl, ModelResponse, UploadedFile
from pydantic_ai.settings import ModelSettings

from heinzel import HeinzelError, UsageEntry
from heinzel.kernel import Billing, ModelOffer, UsageCause
from heinzel.kernel._logging import log_event
from heinzel.kernel.ai._ai_models import PluginModelError, effort_settings, model_failure
from heinzel.modules.heinzel._engine import TurnDeps
from heinzel.modules.heinzel._model_versions import says_no_such_model
from heinzel.services.ai._spent import fresh_input, list_price, price_of
from heinzel.spec._ai_model_types import OUTPUT_TOKENS

if TYPE_CHECKING:
    from heinzel.modules.heinzel._key_limit import Asked, KeyLimit

logger = logging.getLogger(__name__)

FASTEST: Final = 300
"""The most tokens a model writes in a second."""
BYTES: Final = 2
"""A token is so many bytes of a text at least."""
PICTURE: Final = 5_000
"""The most tokens a picture is read as, whatever it weighs: for Claude 4,784, and hz gives smaller ones."""
MAYBE_BILLED: Final = {408, 504}
"""The answers of a provider that gave up while its model worked."""


class TurnNoLongerHoldsError(PluginModelError):
    """What the turn started with no longer holds: its owner, access, model or budget mode. Never a provider's fault."""


def failure(exc: Exception, model: str, *, before_response: bool) -> HeinzelError:
    """What hz says about a failed request on a plugin's model: `model_failure`, kept for this turn."""
    return model_failure(exc, model, before_response=before_response)


def unbilled(exc: BaseException | None) -> bool:
    """Whether nobody is billed for a request that failed with `exc`: it was never sent, or the provider refused it.

    A plugin may have put its own words around the reason, so then the error behind it is asked. Everything else may be
    billed: a request that timed out, or an answer that broke off.
    """
    for _ in range(8):  # a chain of causes, which could be a ring
        if isinstance(exc, UsageLimitExceeded | ConcurrencyLimitExceeded):
            return True
        if isinstance(exc, ModelHTTPError):
            return not exc.in_stream and exc.status_code not in MAYBE_BILLED
        if isinstance(exc, ModelAPIError):
            return isinstance(exc, ModelConnectionError) and exc.phase in {"pool", "connect"}
        if exc is None:
            return False
        exc = exc.__cause__ or exc.__context__
    return False


def _media(value: object) -> Iterator[BinaryContent | FileUrl | UploadedFile]:
    """Find what is no text in a part's content.

    Yields:
        Each picture, file or link, as often as it is sent.
    """
    if isinstance(value, BinaryContent | FileUrl | UploadedFile):
        yield value
    elif isinstance(value, Mapping | list | tuple):
        pairs = isinstance(value, Mapping)
        for item in cast("Mapping[object, object]", value).values() if pairs else cast("Iterable[object]", value):
            yield from _media(item)


def reads(request: ModelRequestContext, window: int | None) -> int:
    """The most tokens a model can read of `request`, and never more than fit into its context window.

    Text, thinking and its signature, the arguments and answers of tools, and files count by their bytes; a picture by
    what a model reads of one, not by its bytes. Of a file that only a link names nobody knows the size: it may fill
    the window.
    """
    given, tokens, linked = f"{request.messages!r}{request.model_request_parameters!r}", 0, False
    parts = [part for message in request.messages for part in getattr(message, "parts", ())]
    for item in (item for part in parts for item in _media(getattr(part, "content", None))):
        if isinstance(item, ImageUrl) or (isinstance(item, BinaryContent) and item.is_image):
            tokens += PICTURE
        elif not isinstance(item, BinaryContent):
            linked = True
        if isinstance(item, BinaryContent) and item.is_image:
            given = given.replace(repr(item.data), "")  # what isn't found goes on counting by its bytes
    tokens += len(given.encode(errors="replace")) // BYTES
    if window is None:
        return tokens
    return window if linked else min(tokens, window)


@dataclass
class PluginTurnGuard(AbstractCapability[TurnDeps]):
    """Continuity, effort and output cap before each request; usage after; clean errors on failure."""

    access: str
    offer: ModelOffer
    settings: dict[str, Any]
    verify: Callable[[], None]
    record: Callable[[UsageEntry], None]
    cause: UsageCause = "chat"
    prices: str | None = None
    """The provider whose list prices hold for the model; None when the plugin names none."""
    billing: Billing | None = None
    """Whether a plan or an account pays, as the plugin says."""
    limit: "KeyLimit | None" = None
    """What the person allows it to cost, when a key pays for each answer."""
    beside: float = 0.0
    """What such a request costs in dollars beside its words: a search has a price of its own (ADR 0213)."""
    gone: Callable[[str], None] | None = None
    """Told when the provider answers that there is no such model (ADR 0256)."""
    heard: Callable[[str | None], None] | None = None
    """Told which model answered, as the provider calls it."""
    unsaid: int = 0
    """How many tokens the model may read that the request does not show: what its own search brings."""
    responses: int = field(default=0, init=False)

    def get_model_settings(self) -> ModelSettings:
        """The chosen effort in the model's style, and hz's output cap."""
        return cast("ModelSettings", dict(self.settings))  # Anthropic's keys pass through to its model

    async def wrap_model_request(
        self,
        ctx: RunContext[TurnDeps],
        *,
        request_context: ModelRequestContext,
        handler: WrapModelRequestHandler,
    ) -> ModelResponse:
        """Check the turn still holds, run the request, record its tokens; a failure is a clean error.

        Raises:
            HeinzelError: If the turn's access, model or owner changed, or the request failed (`PluginModelError`,
                `ModelUnavailableError`), never with the provider's own words.
            PluginModelError: If the provider failed the request.
            TurnNoLongerHoldsError: If the turn no longer holds.
            LimitReachedError: If the person's limit in dollars is reached.
            AgentRunError: Pydantic AI's own outcomes, such as a limit or invalid output, for the engine to judge.
            asyncio.CancelledError: If the turn was stopped.
        """
        del ctx  # The keyword names are fixed by Pydantic's public protocol.
        try:
            await asyncio.to_thread(self.verify)
        except HeinzelError as exc:  # before the first response nothing ran: the turn can be set aside
            raise TurnNoLongerHoldsError(str(exc), before_response=self.responses == 0) from None
        ended = threading.Event()
        try:
            asked = await asyncio.to_thread(self._ask, request_context, ended)
        except asyncio.CancelledError:  # the request is still being written down, and won't be sent
            ended.set()
            raise
        began = time.monotonic()
        try:
            response = await handler(request_context)
        except asyncio.CancelledError:  # stopped while the model worked: it was asked, and nobody knows for how much
            self._broke_off(asked, request_context, time.monotonic() - began)  # no await: the turn is ending
            raise
        except Exception as exc:  # the provider's error never reaches people verbatim
            await asyncio.to_thread(self._failed, asked, exc, request_context, time.monotonic() - began)
            if isinstance(exc, HeinzelError | AgentRunError) and not isinstance(exc, ModelAPIError):
                raise  # a plugin's own words, or the engine's own outcomes: limits, invalid output, cancellation
            if self.gone is not None and says_no_such_model(
                getattr(exc, "status_code", None), getattr(exc, "body", None), self.offer.id
            ):
                await asyncio.to_thread(self.gone, self.offer.id)
            mapped = failure(exc, self.offer.id, before_response=self.responses == 0)
            raise mapped from None
        self.responses += 1
        await asyncio.to_thread(self._note, asked, response)
        return response

    def _ask(self, request: ModelRequestContext, ended: threading.Event | None = None) -> "Asked | None":
        """Hold the request to the person's limits, where a key pays, and write down what it can cost at most.

        A turn that has `ended` by then sends nothing, so nothing goes on counting.

        Raises:
            PluginModelError: If hz has no price for the model.
        """
        if self.limit is None:
            return None
        if (most := self._most(request)) is None:
            msg = f"hz doesn't know what {self.offer.id} costs, so your limits in US dollars can't hold"
            raise PluginModelError(msg, before_response=self.responses == 0)
        asked = self.limit.ask(most)
        if ended is not None and ended.is_set():
            self.limit.paid(asked, 0)
        return asked

    def _most(self, request: ModelRequestContext, seconds: float | None = None) -> float | None:
        """The most a request can cost in dollars: all it is given to read, kept in the cache, and all it may write.

        One that ended after `seconds` wrote no more than a model writes in that time.
        """
        known = (self.offer.context_window, getattr(getattr(request, "model", None), "context_window", None))
        tokens = reads(request, max((window for window in known if window), default=None)) + self.unsaid
        written = int(self.settings.get("max_tokens", OUTPUT_TOKENS))
        if seconds is not None:
            written = min(written, int(seconds * FASTEST))
        costs = [price_of(self.offer.id, self.prices, tokens, written, cached=cached) for cached in (False, True)]
        most = max((usd for usd in costs if usd is not None), default=None)
        return None if most is None else most + self.beside

    def _failed(self, asked: "Asked | None", exc: Exception, request: ModelRequestContext, seconds: float) -> None:
        """Count a request that ended without an answer, unless nobody is billed for it."""
        if isinstance(unused := getattr(exc, "response", None), ModelResponse):  # it came, is paid, is no answer
            self._note(asked, unused)
        elif not unbilled(exc):
            self._broke_off(asked, request, seconds)
        elif self.limit is not None and asked is not None:
            self.limit.paid(asked, 0)

    def _broke_off(self, asked: "Asked | None", request: ModelRequestContext, seconds: float) -> None:
        """Keep the most that a request without an answer can have cost.

        When the person pressed Stop, hz closed the line and the provider ends its work: it wrote no more than it can
        in that time. After anything else, such as a network that went away, it may work on to the end.
        """
        if self.limit is not None and asked is not None and self.limit.stopped():
            most = self._most(request, seconds)
            if most is not None:
                self.limit.paid(asked, most)
        self._log(self._entry())

    def _note(self, asked: "Asked | None", response: ModelResponse) -> None:
        """Record which model answered, what that used, and what it cost where a key pays."""
        if self.heard is not None:
            self.heard(response.model_name)
        usage, usd = response.usage, list_price(response, self.prices)
        usd = None if usd is None else usd + self.beside
        if self.limit is not None and asked is not None:
            # A name the price list doesn't know costs what the model does that was asked.
            paid = price_of(self.offer.id, self.prices, usage.input_tokens, usage.output_tokens)
            if usd is not None or paid is not None:
                self.limit.paid(asked, usd if usd is not None else (paid or 0) + self.beside)
        self._log(
            self._entry().model_copy(
                update={
                    "model": response.model_name or self.offer.id,
                    "input_tokens": fresh_input(usage),
                    "output_tokens": usage.output_tokens,
                    "cache_read_tokens": usage.cache_read_tokens,
                    "cache_write_tokens": usage.cache_write_tokens,
                    "cost_usd": usd,
                }
            )
        )

    def _entry(self) -> UsageEntry:
        """A request of this turn whose tokens and cost nobody knows."""
        return UsageEntry(
            at=datetime.now(UTC), cause=self.cause, access=self.access, model=self.offer.id, billing=self.billing
        )

    def _log(self, entry: UsageEntry) -> None:
        try:
            self.record(entry)
        except Exception as exc:  # noqa: BLE001 - a failing usage log never fails a good answer
            log_event(logger, "ai.usage.record_failed", level=logging.WARNING, error=type(exc).__name__)


def guard(  # noqa: PLR0913 - every part of the turn's policy, by keyword
    *,
    access: str,
    offer: ModelOffer,
    effort: Any,  # noqa: ANN401 - an Effort or None
    verify: Callable[[], None],
    record: Callable[[UsageEntry], None],
    cause: UsageCause,
    prices: str | None = None,
    billing: Billing | None = None,
    limit: "KeyLimit | None" = None,
) -> PluginTurnGuard:
    """The capability for one turn on `offer` through the AI access option `access`."""
    return PluginTurnGuard(access, offer, effort_settings(offer, effort), verify, record, cause, prices, billing, limit)
