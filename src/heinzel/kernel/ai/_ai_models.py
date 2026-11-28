"""The `ai-models` interface: a plugin tells hz which models it has and hands over a Pydantic AI model (ADR 0159).

This is the whole contract between a plugin and hz for AI models, version `AI_MODELS_INTERFACE`:

- `models()` lists the models on offer as `ModelOffer`s; only `id` is required.
- `model(model_id)` returns a ready `pydantic_ai.models.Model`, built however the plugin likes.
- `test(model_id)` is optional: a plugin's own live check of one model.

How the plugin reaches its models, and how it signs in, is its own business: hz never sees it. hz runs the model
with Pydantic AI itself: its `Agent`, streaming, message history and usage. A plugin never runs an agent.

An adapter of `ai-models` is an AI access option of the same name without more code: the kernel derives the
`ai-access` adapter, so `hz ai access use <name>`, Settings and the chat's model picker work.

Compatibility: within interface 1.x, changes are additive only. `ModelOffer` gains optional fields with defaults
and ignores fields it doesn't know. The protocol gains optional methods only, which hz detects before calling.
`AI_MODELS_INTERFACE` names the version a Core implements; a plugin may check it at import.

This is the published path: the declarations live in `heinzel.spec._ai_model_types`, listing, choosing and building
in `heinzel.services.ai._models`. Classes keep this module as their `__module__`, and setting a historical name here
(a test's `monkeypatch` of `LIST_TTL` or `_listings`) reaches the code that reads it. A process of 0.9.52 or 0.9.53
that holds `heinzel.kernel._ai_models` keeps its own objects across a wheel swap.
"""

import contextlib
import fcntl
import json
import logging
import os
import re
import sys as _sys
import tempfile
import threading
import time
import weakref
from collections.abc import Callable, Collection, Generator
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType as _ModuleType
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from heinzel.kernel._config import ModuleSettings
from heinzel.kernel._errors import HeinzelError
from heinzel.kernel._logging import log_event
from heinzel.kernel._text import clean_text
from heinzel.kernel.ai._agents import Effort

if TYPE_CHECKING:
    from heinzel.services.ai._models import (
        build_model,
        choose,
        effort_settings,
        list_offers,
        logger,
        mark_answered,
        model_failure,
        model_for_level,
    )
    from heinzel.spec._ai_model_types import (
        AI_MODELS_INTERFACE,
        BUSY,
        DETAIL_LIMIT,
        EFFORT_BUDGETS,
        KEPT_FIELDS,
        LIST_TIMEOUT,
        LIST_TTL,
        MAX_OFFERS,
        MODEL_ID_PATTERN,
        NONE_CHOSEN,
        OUTPUT_TOKENS,
        PROMPT_CACHE,
        TOO_LONG,
        TOO_LONG_STATUS,
        UNAUTHORIZED,
        AiModelOptions,
        AiModels,
        AiModelsSource,
        Level,
        ModelId,
        ModelOffer,
        ModelUnavailableError,
        PluginModelError,
        Thinking,
    )

_RESIDENT_PATH = "heinzel.kernel._ai_models"
"""Where 0.9.52 and 0.9.53 defined these names; such a process still holds that module after a wheel swap."""

_DECLARED: tuple[str, ...] = (
    "AI_MODELS_INTERFACE",
    "MODEL_ID_PATTERN",
    "ModelId",
    "Thinking",
    "Level",
    "EFFORT_BUDGETS",
    "ModelOffer",
    "ModelUnavailableError",
    "AiModels",
    "UNAUTHORIZED",
    "TOO_LONG_STATUS",
    "TOO_LONG",
    "BUSY",
    "PluginModelError",
    "OUTPUT_TOKENS",
    "PROMPT_CACHE",
    "AiModelsSource",
    "AiModelOptions",
    "LIST_TIMEOUT",
    "LIST_TTL",
    "MAX_OFFERS",
    "NONE_CHOSEN",
    "DETAIL_LIMIT",
    "KEPT_FIELDS",
)
_SERVED: tuple[str, ...] = (
    "model_failure",
    "effort_settings",
    "logger",
    "list_offers",
    "mark_answered",
    "choose",
    "model_for_level",
    "build_model",
    "_Listing",
    "_listings",
    "_listings_lock",
    "_validated",
    "_fetch",
    "_keep",
    "_kept",
    "_listing_of",
    "_forget",
    "_listed",
    "_unanswered_cache",
    "_unanswered_lock",
    "_mark_lock",
    "_unanswered",
    "_locked",
    "_write_ids",
)
_OWN: tuple[str, ...] = (
    "contextlib",
    "fcntl",
    "json",
    "logging",
    "os",
    "re",
    "tempfile",
    "threading",
    "time",
    "weakref",
    "ModuleSettings",
    "HeinzelError",
    "log_event",
    "clean_text",
    "Effort",
)
"""Names this file binds itself that the moved code also reads at call time."""


def _leaves() -> tuple[_ModuleType, ...]:
    """The modules behind this path: the resident 0.9.52 or 0.9.53 one when a process holds it, else spec and services.

    A process of those releases keeps one listing per adapter, one `ModelOffer` and one error type across the swap.
    """
    resident = _sys.modules.get(_RESIDENT_PATH)
    if resident is not None and all(name in vars(resident) for name in (*_DECLARED, *_SERVED, "PluginModelChoice")):
        return (resident,)
    import heinzel.services.ai._models as runtime  # noqa: PLC0415 - only a generation without a resident module
    import heinzel.spec._ai_model_types as types  # noqa: PLC0415 - only a generation without a resident module

    return (types, runtime)


_sources = _leaves()


def _export(name: str) -> Any:  # noqa: ANN401 - whatever the leaf defines under that name
    """The object behind one name of this path, from the first leaf that defines it."""
    return next(vars(leaf)[name] for leaf in _sources if name in vars(leaf))


# Every historical name the moved code reads at call time: setting it here sets it in each leaf that reads it.
_PATCH_POINTS: dict[str, tuple[tuple[_ModuleType, str], ...]] = {
    name: tuple((leaf, name) for leaf in _sources if name in vars(leaf)) for name in (*_DECLARED, *_SERVED, *_OWN)
}

if not TYPE_CHECKING:
    AI_MODELS_INTERFACE = _export("AI_MODELS_INTERFACE")
    MODEL_ID_PATTERN = _export("MODEL_ID_PATTERN")
    ModelId = _export("ModelId")
    Thinking = _export("Thinking")
    Level = _export("Level")
    EFFORT_BUDGETS = _export("EFFORT_BUDGETS")
    ModelOffer = _export("ModelOffer")
    ModelUnavailableError = _export("ModelUnavailableError")
    AiModels = _export("AiModels")
    UNAUTHORIZED = _export("UNAUTHORIZED")
    TOO_LONG_STATUS = _export("TOO_LONG_STATUS")
    TOO_LONG = _export("TOO_LONG")
    BUSY = _export("BUSY")
    PluginModelError = _export("PluginModelError")
    OUTPUT_TOKENS = _export("OUTPUT_TOKENS")
    PROMPT_CACHE = _export("PROMPT_CACHE")
    AiModelsSource = _export("AiModelsSource")
    AiModelOptions = _export("AiModelOptions")
    LIST_TIMEOUT = _export("LIST_TIMEOUT")
    LIST_TTL = _export("LIST_TTL")
    MAX_OFFERS = _export("MAX_OFFERS")
    NONE_CHOSEN = _export("NONE_CHOSEN")
    DETAIL_LIMIT = _export("DETAIL_LIMIT")
    KEPT_FIELDS = _export("KEPT_FIELDS")
    model_failure = _export("model_failure")
    effort_settings = _export("effort_settings")
    logger = _export("logger")
    list_offers = _export("list_offers")
    mark_answered = _export("mark_answered")
    choose = _export("choose")
    model_for_level = _export("model_for_level")
    build_model = _export("build_model")
    _Listing = _export("_Listing")
    _listings = _export("_listings")
    _listings_lock = _export("_listings_lock")
    _validated = _export("_validated")
    _fetch = _export("_fetch")
    _keep = _export("_keep")
    _kept = _export("_kept")
    _listing_of = _export("_listing_of")
    _forget = _export("_forget")
    _listed = _export("_listed")
    _unanswered_cache = _export("_unanswered_cache")
    _unanswered_lock = _export("_unanswered_lock")
    _mark_lock = _export("_mark_lock")
    _unanswered = _export("_unanswered")
    _locked = _export("_locked")
    _write_ids = _export("_write_ids")


class PluginModelChoice(ModuleSettings):
    """The plugin model hz runs and its effort, as `[ai.access]` says: read by hz's engine before each turn.

    The `ai.access` module declares these fields for Settings and documentation; this reader is the kernel's own, so
    the engine doesn't depend on that module (ADR 0159).
    """

    plugin_model: str | None = Field(default=None, pattern=MODEL_ID_PATTERN)
    plugin_effort: Effort | None = None

    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"plugin_model", "plugin_effort"})


if not TYPE_CHECKING and len(_sources) == 1:  # the resident generation keeps its own settings class
    PluginModelChoice = _export("PluginModelChoice")

__all__ = [
    "AI_MODELS_INTERFACE",
    "BUSY",
    "DETAIL_LIMIT",
    "EFFORT_BUDGETS",
    "KEPT_FIELDS",
    "LIST_TIMEOUT",
    "LIST_TTL",
    "MAX_OFFERS",
    "MODEL_ID_PATTERN",
    "NONE_CHOSEN",
    "OUTPUT_TOKENS",
    "PROMPT_CACHE",
    "TOO_LONG",
    "TOO_LONG_STATUS",
    "TYPE_CHECKING",
    "UNAUTHORIZED",
    "AiModelOptions",
    "AiModels",
    "AiModelsSource",
    "Annotated",
    "Any",
    "BaseModel",
    "Callable",
    "ClassVar",
    "Collection",
    "ConfigDict",
    "Effort",
    "Field",
    "Generator",
    "HeinzelError",
    "Level",
    "Literal",
    "ModelId",
    "ModelOffer",
    "ModelUnavailableError",
    "ModuleSettings",
    "Path",
    "PluginModelChoice",
    "PluginModelError",
    "Protocol",
    "StringConstraints",
    "Thinking",
    "ValidationError",
    "build_model",
    "cast",
    "choose",
    "clean_text",
    "contextlib",
    "dataclass",
    "effort_settings",
    "fcntl",
    "field",
    "json",
    "list_offers",
    "log_event",
    "logger",
    "logging",
    "mark_answered",
    "model_failure",
    "model_for_level",
    "os",
    "re",
    "tempfile",
    "threading",
    "time",
    "weakref",
]


class _CompatibilityModule(_ModuleType):
    """Keep historical patch points synchronized, including deletion and restoration."""

    def __setattr__(self, name: str, value: object) -> None:
        for leaf, target in _PATCH_POINTS.get(name, ()):
            setattr(leaf, target, value)
        super().__setattr__(name, value)

    def __delattr__(self, name: str) -> None:
        super().__delattr__(name)
        for leaf, target in _PATCH_POINTS.get(name, ()):
            delattr(leaf, target)


_sys.modules[__name__].__class__ = _CompatibilityModule
