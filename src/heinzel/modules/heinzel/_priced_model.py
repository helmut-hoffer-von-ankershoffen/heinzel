"""Experimental request-by-request reservation for one verified Responses API pricing snapshot.

This adapter is not registered or exposed. Pricing snapshots are not contractual guarantees against changes;
provider conformance, trusted grants and all billing classes require independent verification before product use.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._budget_reservation",
    "heinzel.modules.heinzel._session_protocol",
    "heinzel.modules.heinzel._turn_authority_fence",
]

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import cast

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryFeedbackPart,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    ToolSearchReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings

from heinzel import HeinzelError
from heinzel.modules.heinzel._budget_reservation import PriceEnvelope, reserve_model_spend
from heinzel.modules.heinzel._session_protocol import SessionRepository
from heinzel.modules.heinzel._turn_authority_fence import TurnAuthorityFence

MODEL = "openai:gpt-4.1-mini-2025-04-14"
# Verify the pinned snapshot and standard text rates before refreshing this 30-day review window.
# https://developers.openai.com/api/docs/models/gpt-4.1-mini
# https://developers.openai.com/api/docs/deprecations
# The provider retires this snapshot on 2027-01-14; replace the model before then.
# The window gates releases (scripts/price_freshness.py in scripts/release.sh), never an installed version: after
# FRESH_UNTIL the rates keep pricing proposals and turns, and reviews say "Prices as of CHECKED" (el89).
REVISION = "openai-gpt-4.1-mini-standard-2026-12-06"
CHECKED = datetime(2026, 12, 6, 9, 30, tzinfo=UTC)
FRESH_UNTIL = datetime(2027, 1, 5, 9, 30, tzinfo=UTC)
CONTEXT = 1_047_576
MAX_OUTPUT = 32_768
MAX_REQUESTS = 100


ENDPOINT = "https://api.openai.com/v1"


def priced(access: str, model: str, endpoint: str) -> bool:
    """Whether a pricing policy covers `model` through `access` at `endpoint`: only the pinned direct OpenAI model.

    A plugin's models and other endpoints report no dollar cost, so a dollar-capped grant refuses them (ADR 0159).
    """
    return access == "pydantic-ai" and model == MODEL and endpoint.rstrip("/") == ENDPOINT


def price_note(now: datetime) -> str | None:
    """Name the price date once the snapshot is older than its review window; None while it is fresh."""
    return f"Prices as of {CHECKED:%Y-%m-%d}" if now.astimezone(UTC) >= FRESH_UNTIL else None


def resolve_pricing(model: str, mode: str, now: datetime) -> tuple[Decimal, Decimal]:
    """Return the published standard text-rate snapshot for the one pinned model, also after its review window.

    Raises:
        HeinzelError: If the model or billing mode is unsupported, or the clock is naive or before the check.
    """
    if now.tzinfo is None or now.astimezone(UTC) < CHECKED or model != MODEL or mode != "standard":
        msg = "The model pricing policy is missing, stale or unsupported"
        raise HeinzelError(msg)
    return Decimal("0.40"), Decimal("1.60")


class ReservedModel(WrapperModel):
    """Reserve the model's full context and bounded output before each generation request.

    Only a trusted caller may construct this internal wrapper; it must validate provider identity, exact endpoint,
    model snapshot, credential, policy revisions and grants. Fake transports are used solely in offline tests.
    """

    def __init__(  # noqa: PLR0913 - distinct trusted policy fields
        self,
        model: Model,
        repository: SessionRepository,
        session: str,
        turn: str,
        *,
        message_cap: Decimal,
        max_requests: int,
        max_turn_tokens: int,
        max_turn_output_tokens: int,
        session_cap: Decimal,
        owner_cap: Decimal,
        now: Callable[[], datetime],
        require_initialized: bool = False,
        verify_authority: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(model)
        self._fence: TurnAuthorityFence | None = None
        self._verify_authority = verify_authority
        self._require_initialized = require_initialized
        self._repository = repository
        self._session = session
        self._turn = turn
        self._owner = repository.principal_id
        if type(max_requests) is not int or not 1 <= max_requests <= MAX_REQUESTS:
            msg = "The model requires a bounded request count"
            raise HeinzelError(msg)
        self._max_requests = max_requests
        self._max_turn_tokens = max_turn_tokens
        self._max_turn_output_tokens = max_turn_output_tokens
        self._message_cap = message_cap
        self._session_cap = session_cap
        self._owner_cap = owner_cap
        self._now = now
        resolve_pricing(MODEL, "standard", self._now())
        self._calls = 0

    @classmethod
    def for_openai(  # noqa: PLR0913 - every budget is an independent policy value
        cls,
        model: Model,
        repository: SessionRepository,
        session: str,
        turn: str,
        *,
        message_cap: Decimal,
        max_requests: int,
        max_turn_tokens: int,
        max_turn_output_tokens: int,
        session_cap: Decimal,
        owner_cap: Decimal,
        now: Callable[[], datetime],
        verify_authority: Callable[[], None] | None = None,
    ) -> "ReservedModel":
        """Accept only the pinned direct OpenAI Responses model and canonical endpoint.

        Raises:
            HeinzelError: If the provider, snapshot or endpoint cannot be established.
        """
        try:
            from pydantic_ai.models.openai import OpenAIResponsesModel  # noqa: PLC0415 - optional provider
        except ImportError:
            msg = "The OpenAI provider is not installed for this model"
            raise HeinzelError(msg) from None
        if (
            not isinstance(model, OpenAIResponsesModel)
            or bool(model.settings)
            or model.model_name != "gpt-4.1-mini-2025-04-14"
            or (model.base_url or "").rstrip("/") != "https://api.openai.com/v1"
        ):
            msg = "This provider, model snapshot or endpoint is not supported by the pricing policy"
            raise HeinzelError(msg)
        return cls(
            model,
            repository,
            session,
            turn,
            message_cap=message_cap,
            max_requests=max_requests,
            max_turn_tokens=max_turn_tokens,
            max_turn_output_tokens=max_turn_output_tokens,
            session_cap=session_cap,
            owner_cap=owner_cap,
            now=now,
            require_initialized=True,
            verify_authority=verify_authority,
        )

    def bind_fence(self, fence: TurnAuthorityFence) -> None:
        """Bind the caller's active turn lease before an approved turn runs."""
        fence.bind(self._repository, self._session)
        self._fence = fence

    async def request(  # noqa: C901, PLR0912 - one request passes every limit before dispatch
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        """Validate text-only requests; reserve worst-case context and output before every provider dispatch.

        Raises:
            HeinzelError: If policy, request shape, counting or reservation cannot be verified.
        """
        if self._repository.principal_id != self._owner:
            msg = "The model reservation belongs to a different owner"
            raise HeinzelError(msg)
        if self._fence is not None:
            self._fence.check(self._verify_authority)
        elif self._verify_authority is not None:
            self._verify_authority()
        input_rate, output_rate = resolve_pricing(MODEL, "standard", self._now())
        if self._calls >= self._max_requests:
            msg = "The model request limit has been reached"
            raise HeinzelError(msg)
        settings = dict(model_settings or {})
        # hz's own tool search runs here, not at the provider (ADR 0215).
        hosted = [
            tool
            for tool in model_request_parameters.native_tools
            if (getattr(tool, "kind", None), getattr(tool, "strategy", None)) != ("tool_search", "custom")
        ]
        if set(settings) - {"max_tokens"} or hosted:
            msg = "This request uses unsupported provider settings or hosted tools"
            raise HeinzelError(msg)
        output = settings.get("max_tokens")
        if type(output) is not int or not 1 <= output <= MAX_OUTPUT:
            msg = "The model requires an explicit supported output-token bound"
            raise HeinzelError(msg)
        # Divide the approved turn-wide output ceiling among permitted requests. The owner ledger still
        # atomically enforces the aggregate, including prior reservations and interrupted attempts.
        output = min(output, max(1, self._max_turn_output_tokens // self._max_requests))
        for message in messages:
            if isinstance(message, ModelRequest):
                for part in message.parts:
                    text = isinstance(part, ToolSearchReturnPart) or isinstance(getattr(part, "content", None), str)
                    known = (SystemPromptPart, UserPromptPart, ToolReturnPart, RetryFeedbackPart)
                    if not isinstance(part, known) or not text:  # a search's answer is names, sent as text
                        msg = "This pricing policy supports text-only input"
                        raise HeinzelError(msg)
            elif isinstance(cast("object", message), ModelResponse):
                if any(not isinstance(part, (TextPart, ToolCallPart)) for part in message.parts):
                    msg = "This pricing policy supports text-only input"
                    raise HeinzelError(msg)
            else:
                msg = "This pricing policy supports text-only input"  # runtime guard
                raise HeinzelError(msg)
        # Counting is a remote provider call. Reserve the full supported context without contacting the provider.
        settings.update({"max_tokens": output, "openai_service_tier": "default", "max_retries": 0})
        resolve_pricing(MODEL, "standard", self._now())
        self._calls += 1
        request = f"{self._turn}-{self._calls}"
        envelope = PriceEnvelope(
            model=MODEL,
            price_revision=REVISION,
            max_input_tokens=CONTEXT,
            max_output_tokens=output,
            max_requests=1,
            input_usd_per_million=input_rate,
            output_usd_per_million=output_rate,
        )
        reserved = reserve_model_spend(
            self._repository,
            self._session,
            request,
            envelope,
            turn_id=self._turn,
            max_turn_tokens=self._max_turn_tokens,
            max_turn_output_tokens=self._max_turn_output_tokens,
            message_cap=self._message_cap,
            require_initialized=self._require_initialized,
            session_cap=self._session_cap,
            owner_cap=self._owner_cap,
        )
        if reserved.disposition != "reserved":
            msg = "A prior reservation cannot authorize another model request"
            raise HeinzelError(msg)
        resolve_pricing(MODEL, "standard", self._now())
        if self._fence is not None:
            self._fence.check(self._verify_authority)
        elif self._verify_authority is not None:
            self._verify_authority()
        return await self.wrapped.request(messages, settings, model_request_parameters)  # type: ignore[arg-type]
