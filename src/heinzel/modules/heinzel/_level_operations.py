"""Owner-private operations that read and set a Heinzel's intelligence level (ADR 0158).

Not on MCP: a model can't change its own level. Setting goes through the profile and an idempotent request id, like the
name and the look, and over the exact revision if it names one.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._claude_sign_in",
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._levels",
    "heinzel.modules.heinzel._servers_ahead",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._turn_ahead",
    "heinzel.modules.heinzel._user_chat",
]

from typing import Annotated

from pydantic import Field

from heinzel import HeinzelError, Module
from heinzel.kernel import Effort, Kernel
from heinzel.modules.heinzel._claude_sign_in import claude_problem
from heinzel.modules.heinzel._key_limit import limit_behind
from heinzel.modules.heinzel._levels import Level, LevelChange, TurnLevel
from heinzel.modules.heinzel._servers_ahead import wake_servers
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.modules.heinzel._turn_ahead import is_in_the_app, load_ahead
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.core import _jobs_changed
from heinzel.spec._model import BaseModel

Request = Annotated[RequestId, Field(description="A stable client request id; reuse it only for an exact retry.")]
Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]


class LevelRunsAs(BaseModel):
    """What a turn of this Heinzel would run on now: for its details, never shown in the chat."""

    provider: str | None = Field(description="The plugin's AI access option; none for the configured AI access.")
    model: str | None = Field(description="The model id; none when the provider runs its own default.")
    effort: Effort | None = Field(description="The effort passed; none when the model takes none.")
    level: TurnLevel = Field(description="The level asked, the level it runs as, the rule and how it was chosen.")


class LevelView(BaseModel):
    """A Heinzel's level, provider and exact model, the profile revision they were read at, and what they run as."""

    session_id: SessionId = Field(description="The owner's durable Heinzel.")
    level: Level = Field(description="How hard this Heinzel thinks: auto, low, medium or high.")
    provider: str | None = Field(description="Its AI provider; none for the configured AI access.")
    model: str | None = Field(
        description="Its exact model, an advanced choice that wins over the level; none for none."
    )
    profile_revision: int = Field(description="The profile revision to pass to set-level.", ge=1)
    runs_as: LevelRunsAs | None = Field(
        description="What a turn runs on now; none when it can't start, and `problem` says why."
    )
    problem: str | None = Field(description="Why a turn couldn't start on this choice now; none when it can.")
    limit: str | None = Field(
        default=None, description="The setting whose limit in dollars is that reason, e.g. `heinzel.session_max_usd`."
    )


def level_view(chat: UserChatService, crud: SessionCrud, session_id: str) -> LevelView:
    """Read the Heinzel's intelligence and preview what a turn would run on, without starting one."""
    intelligence, revision = crud.intelligence(session_id)
    runs_as: LevelRunsAs | None = None
    problem: str | None = None
    try:
        plugin = chat.plugin_selected(session_id)
        problem = chat.access_problem(session_id)
        if plugin is not None and plugin.level is not None and problem is None:
            runs_as = LevelRunsAs(
                provider=plugin.source.name, model=plugin.offer.id, effort=plugin.effort, level=plugin.level
            )
        elif plugin is None:
            choice = chat.claude_level(session_id)
            problem = problem or claude_problem(chat, session_id)
            if choice is not None and problem is None:
                runs_as = LevelRunsAs(
                    provider=intelligence.provider, model=choice.model, effort=None, level=choice.record
                )
    except HeinzelError as exc:
        problem = str(exc)
    return LevelView(
        session_id=session_id,
        level=intelligence.level,
        provider=intelligence.provider,
        model=intelligence.model,
        profile_revision=revision,
        runs_as=runs_as,
        problem=problem,
        limit=limit_behind(crud, session_id, problem),
    )


def register_level_operations(module: Module) -> None:
    """Declare the owner-private read and set of a Heinzel's intelligence level."""

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def level(chat: UserChatService, service: SessionCrud, kernel: Kernel, session_id: Identity) -> LevelView:
        """Read this Heinzel's intelligence level, provider and exact model, and what a turn runs on now."""
        if is_in_the_app(chat.current):  # the app asks this as it opens a chat
            load_ahead(chat, session_id)
            wake_servers(kernel, service, session_id)
        return level_view(chat, service, session_id)

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def set_level(  # noqa: PLR0913, PLR0917 - flat private body binds request identity and profile revision
        chat: UserChatService,
        service: SessionCrud,
        kernel: Kernel,
        session_id: Identity,
        request_id: Request,
        expected_revision: Annotated[
            int | None,
            Field(
                description="The exact profile_revision you last read: another one by now refuses this. Left out: only "
                "what you name here is changed, on top of how it stands now.",
                strict=True,
                ge=1,
            ),
        ] = None,
        level: Annotated[
            Level | None, Field(description="auto, low, medium or high; null leaves it unchanged.")
        ] = None,
        provider: Annotated[
            str | None,
            Field(
                description="An AI access option's name; empty for the configured one; null leaves it.", max_length=64
            ),
        ] = None,
        model: Annotated[
            str | None,
            Field(description="An exact model id; empty clears it; null leaves it unchanged.", max_length=200),
        ] = None,
    ) -> LevelView:
        """Set this Heinzel's level, provider or exact model."""
        change = LevelChange(level=level, provider=provider, model=model)
        service.profile(session_id, request_id, expected_revision, level=change)
        _jobs_changed.tell(kernel.settings.state_dir)
        return level_view(chat, service, session_id)
