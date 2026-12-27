"""How a plugin signs in to its models, as far as hz shows and helps: its state, and a key typed in Settings (ADR 0159).

The sign-in stays the plugin's own business: hz asks for its words and hands it a key the person typed, which the
plugin keeps with its own credentials. hz never reads a key back, and a plugin that says nothing is taken as before.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextvars
import logging
import threading
import time
from typing import TYPE_CHECKING, Annotated, Literal, Protocol

from pydantic import ConfigDict, Field, StringConstraints

from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.services.core._own_keychain import KeychainClosedError
from heinzel.spec._ai_model_types import LIST_TIMEOUT, AiModelsSource
from heinzel.spec._errors import HeinzelError
from heinzel.spec._model import BaseModel
from heinzel.spec._text import clean_text

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)

Words = Annotated[str, StringConstraints(max_length=300)]


class ModelSignIn(BaseModel):
    """What a plugin's `sign_in()` says, held to this; fields hz doesn't know are ignored."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    signed_in: bool | None = Field(default=None, description="Whether it can reach its models; none when unsure.")
    says: Words = Field(default="", description="Which sign-in it uses, or how to get one, in a sentence.")
    needs: Words = Field(default="", description="The one thing missing, in a few words, e.g. `Add an API key`.")
    fix: Words = Field(default="", description="A command that signs in, for people who like one.")
    key: Literal["kept", "missing"] | None = Field(
        default=None, description="Whether it keeps the key it can take; none when it takes none."
    )


def sign_in_of(source: AiModelsSource, timeout: float = LIST_TIMEOUT) -> ModelSignIn | None:
    """How the plugin is signed in, asked offline; None when it doesn't say, fails or takes too long."""
    ask = getattr(source.adapter, "sign_in", None)
    if not callable(ask):
        return None
    found: list[ModelSignIn] = []

    def run() -> None:
        try:
            said = ModelSignIn.model_validate(ask())
        except Exception as exc:  # noqa: BLE001 - isolate plugins: its option still lists its models
            log_event(logger, "ai.models.sign_in_failed", level=logging.WARNING, option=source.name, error=broke(exc))
            return
        words = {name: clean_text(getattr(said, name)) for name in ("says", "needs", "fix")}
        found.append(said.model_copy(update=words))

    context = contextvars.copy_context()
    thread = threading.Thread(target=lambda: context.run(run), name="ai-models-sign-in", daemon=True)
    thread.start()
    thread.join(timeout)
    return found[0] if found else None


_asked: dict[tuple[str, str], tuple[float, str | None]] = {}
_FRESH = 10.0
"""Seconds an answer holds for `signed_out`, which every look at a Heinzel's page asks."""


def signed_out(source: AiModelsSource) -> str | None:
    """Why the plugin's models can't be used now, in its own words; None when it is signed in or doesn't say."""
    name = (source.name, source.version)
    known = _asked.get(name)
    if known is not None and time.monotonic() - known[0] < _FRESH:
        return known[1]
    said = sign_in_of(source)
    problem = None if said is None or said.signed_in is not False else said.says or f"{source.name} is not signed in."
    _asked[name] = (time.monotonic(), problem)
    return problem


class TakesKey(Protocol):
    """An installed adapter of a plugin that may take a key: its models, or a search service (ADR 0226)."""

    @property
    def name(self) -> str:
        """The adapter's name."""
        ...

    @property
    def distribution(self) -> str:
        """The plugin's distribution."""
        ...

    @property
    def version(self) -> str:
        """The plugin's version."""
        ...

    @property
    def adapter(self) -> object:
        """The adapter itself."""
        ...


def keep_key(source: TakesKey, key: str | None) -> None:
    """Hand the plugin the key a person typed, or with None have it forget the one it keeps.

    Raises:
        HeinzelError: If the plugin takes no key or can't keep it; never with the key in the message.
    """
    name, given = ("forget_key", ()) if key is None else ("keep_key", (key,))
    call: Callable[..., object] | None = getattr(source.adapter, name, None)
    if not callable(call):
        msg = f"{source.name} takes no key"
        raise HeinzelError(msg)
    try:
        call(*given)
    except KeychainClosedError as exc:
        why = str(exc)
        if not why or (key is not None and key in why):  # a plugin may have raised it
            why = "the keychain refused"
        msg = f"The key was not {'removed' if key is None else 'kept'}. {why[0].upper()}{why[1:]}."
        raise HeinzelError(msg) from None
    except Exception as exc:  # noqa: BLE001 - the plugin's own words may repeat what it was given
        log_event(logger, f"ai.models.{name}", level=logging.WARNING, option=source.name, error=broke(exc))
        msg = f"The key was not {'removed' if key is None else 'kept'}: the keychain or {source.distribution} refused"
        raise HeinzelError(msg) from None
    _asked.pop((source.name, source.version), None)
    log_event(logger, f"ai.models.{name}", option=source.name)
