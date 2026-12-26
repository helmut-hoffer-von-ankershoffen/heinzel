"""Listing, choosing and building a plugin's models for hz's Pydantic AI engine (ADR 0159).

The services behind `heinzel.kernel.ai._ai_models`, which re-exports them under the published path: one listing per
adapter on a daemon thread with a short reuse window, the last good list kept across a restart, the marks of
`hz ai access test --all`, the choice of a model and the build of the plugin's Pydantic AI model. The interface's
types are declarations in `heinzel.spec._ai_model_types`.
"""

import contextlib
import fcntl
import json
import logging
import os
import tempfile
import threading
import time
import weakref
from collections.abc import Callable, Collection, Generator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from pydantic import ValidationError

from heinzel.services.core._durable_state import StateUnreadableError, load, refused_once
from heinzel.services.core._logging import log_event
from heinzel.spec._agent_models import Effort
from heinzel.spec._ai_model_types import (
    BUSY,
    DETAIL_LIMIT,
    EFFORT_BUDGETS,
    KEPT_FIELDS,
    LIST_TIMEOUT,
    LIST_TTL,
    MAX_OFFERS,
    NONE_CHOSEN,
    OUTPUT_TOKENS,
    PROMPT_CACHE,
    TOO_LONG,
    TOO_LONG_STATUS,
    UNAUTHORIZED,
    AiModelsSource,
    Level,
    ModelOffer,
    ModelUnavailableError,
    PluginModelError,
)
from heinzel.spec._errors import HeinzelError
from heinzel.spec._text import clean_text

_PUBLISHED_MODULE = "heinzel.kernel.ai._ai_models"


def model_failure(exc: Exception, model: str, *, before_response: bool = False) -> HeinzelError:
    """What hz says about a failed request on a plugin's model, from its kind and HTTP status only (ADR 0159).

    Never the provider's response body, the exception's text or a header: a proxy's error may echo a token. For hz's
    engine on every path: chat, drafts, schedules and the engine runner.
    """
    from pydantic_ai.exceptions import (  # noqa: PLC0415 - only when a request failed
        ModelAPIError,
        ModelConnectionError,
        ModelHTTPError,
        ModelRateLimitError,
        ModelServerError,
    )
    from pydantic_ai.exceptions import ModelUnavailableError as ProviderUnavailableError  # noqa: PLC0415

    status = exc.status_code if isinstance(exc, ModelHTTPError) else None
    code = f" ({status})" if status is not None else ""
    if status in TOO_LONG_STATUS and isinstance(exc, ModelHTTPError) and TOO_LONG.search(str(exc.body or "")):
        message = (
            f"The conversation is longer than the model can read{code}: start a new chat, or pick a model with a "
            "larger context window."
        )
    elif status in UNAUTHORIZED:
        message = f"The provider refused the request{code}: check the plugin's sign-in."
    elif status == 404 or (isinstance(exc, ProviderUnavailableError) and status not in BUSY):  # noqa: PLR2004
        return ModelUnavailableError(model, [], "the provider doesn't know it or can't serve it now")
    elif status in BUSY or isinstance(exc, ModelRateLimitError):
        message = f"The provider is busy or rate-limited{code}; try again shortly."
    elif isinstance(exc, ModelConnectionError):
        message = "Couldn't reach the plugin's model; check the network and the plugin's endpoint."
    elif isinstance(exc, ModelServerError) or (status is not None and status >= 500):  # noqa: PLR2004
        message = f"The provider failed the request{code}; try again later."
    elif isinstance(exc, ModelAPIError):
        message = f"The provider rejected the request{code}."
    else:
        message = f"The plugin's model failed ({type(exc).__name__})."
    return PluginModelError(message, before_response=before_response)


def effort_settings(offer: ModelOffer, effort: Effort | None) -> dict[str, Any]:
    """Model settings for one request on `offer`: hz's output cap, prompt caching, Anthropic's settings for `effort`.

    The output cap leaves room for a model's thinking, which Anthropic counts within `max_tokens`; an `adaptive` model
    may think without being asked for an effort too. Pydantic AI lowers a cap above what a model can write. With no
    effort, or a model that takes none, no thinking settings: the plugin's model keeps its own.
    """
    if offer.thinking is None or (effort is None and offer.thinking == "budget"):
        return {"max_tokens": OUTPUT_TOKENS, **PROMPT_CACHE}
    room = EFFORT_BUDGETS[effort or "high"]
    capped = {"max_tokens": room + OUTPUT_TOKENS, **PROMPT_CACHE}
    if effort is None:
        return capped
    if offer.thinking == "budget":
        return {**capped, "anthropic_thinking": {"type": "enabled", "budget_tokens": room}}
    return {**capped, "anthropic_thinking": {"type": "adaptive"}, "anthropic_effort": effort}


logger = logging.getLogger(_PUBLISHED_MODULE)
"""The published logger name, so log configuration and filters keep matching."""


@dataclass
class _Listing:
    """One plugin's list: the last good one, when it was got, what the last call said, and the call in flight."""

    __module__ = _PUBLISHED_MODULE

    offers: list[ModelOffer] | None = None
    at: float = 0.0
    skipped: str = ""
    problem: str = ""
    done: threading.Event | None = None
    saved: str = ""
    lock: threading.Lock = field(default_factory=threading.Lock)


_listings: dict[int, tuple[Callable[[], object | None], _Listing]] = {}
"""Per adapter object, by identity: the entry holds a weak reference (or, for an adapter that can't have one, the
adapter itself) and is checked against it, so a rebuilt adapter never gets a freed one's list, and two equal adapter
objects never share one. A weakly referenced adapter's entry goes away with it."""
_listings_lock = threading.RLock()  # re-entrant: a freed adapter's callback may run while it is held


def _validated(found: object) -> tuple[list[ModelOffer], str]:
    """The valid offers `models()` returned, without repeated ids, the plugin's order kept, and what was skipped.

    One bad row is skipped and logged, never the whole list: the list comes from a database hz can't see, and a
    newer plugin may send a value an older hz doesn't know.

    Raises:
        TypeError: If it isn't a list at all.
    """
    if not isinstance(found, list):
        msg = f"models() returned {type(found).__name__}, not a list of ModelOffer"
        raise TypeError(msg)
    rows = cast("list[object]", found)
    offers: dict[str, ModelOffer] = {}
    skipped: list[str] = []
    for item in rows[:MAX_OFFERS]:
        try:
            offer = ModelOffer.model_validate(item.model_dump() if isinstance(item, ModelOffer) else item)
        except ValidationError as exc:
            skipped.append(clean_text(str(exc.errors()[0]["msg"]))[:80])
            continue
        offers.setdefault(offer.id, offer)
    notes = [f"{len(skipped)} offers skipped: {skipped[0]}"] if skipped else []
    if len(rows) > MAX_OFFERS:
        notes.append(f"only the first {MAX_OFFERS} of {len(rows)} offers are shown")
    if notes:
        log_event(logger, "ai.models.offers_skipped", level=logging.WARNING, skipped=len(skipped), rows=len(rows))
    return list(offers.values()), "; ".join(notes)


def _fetch(source: AiModelsSource, listing: _Listing, done: threading.Event) -> None:
    """Ask the plugin once, on a daemon thread, and keep what it said; never raises."""
    try:
        offers, skipped = _validated(source.adapter.models())
    except Exception as exc:  # noqa: BLE001 - a plugin's failure is a note, never a crash of the listing
        problem = clean_text(f"its model list failed ({type(exc).__name__}: {exc})")[:DETAIL_LIMIT]
        with listing.lock:
            listing.problem = problem
    else:
        with listing.lock:
            listing.offers, listing.skipped, listing.problem, listing.at = offers, skipped, "", time.monotonic()
        if source.kept is not None:
            _keep(source.kept, offers, listing)
    finally:
        with listing.lock:
            listing.done = None
        done.set()


def _keep(path: Path, offers: list[ModelOffer], listing: _Listing) -> None:
    """Keep `offers`' ids in `path`, mode 0600, replaced atomically when they changed; never raises."""
    text = json.dumps([o.model_dump(include=set(KEPT_FIELDS)) for o in offers])
    if text == listing.saved:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".json")  # mode 0600
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                file.write(text)
            Path(temporary).replace(path)
        finally:
            with contextlib.suppress(OSError):
                Path(temporary).unlink(missing_ok=True)
    except OSError as exc:
        log_event(logger, "ai.models.keep_failed", level=logging.WARNING, error=type(exc).__name__)
        return
    listing.saved = text


def _kept(path: Path | None) -> list[ModelOffer]:
    """The list kept in `path` by an earlier process; none when missing, unreadable or corrupt."""
    if path is None:
        return []
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as file:
            rows: object = json.loads(file.read(MAX_OFFERS * 400))
        offers, _skipped = _validated(rows)
    except (OSError, ValueError, TypeError):
        return []
    return offers


def _listing_of(adapter: object) -> _Listing:
    """The listing of `adapter`, made on first use; the caller holds `_listings_lock`."""
    key = id(adapter)
    found = _listings.get(key)
    if found is not None and found[0]() is adapter:
        return found[1]
    try:
        ref: Callable[[], object | None] = weakref.ref(adapter, lambda _gone: _forget(key))
    except TypeError:  # can't be weakly referenced: keep the adapter itself, so its id can't be reused meanwhile
        ref = lambda: adapter  # noqa: E731 - a strong reference with the same shape as a weak one
    listing = _Listing()
    _listings[key] = (ref, listing)
    return listing


def _forget(key: int) -> None:
    """Drop a freed adapter's listing, unless another adapter took its id meanwhile."""
    with _listings_lock:
        found = _listings.get(key)
        if found is not None and found[0]() is None:
            del _listings[key]


def list_offers(
    source: AiModelsSource, timeout: float = LIST_TIMEOUT, *, raw: bool = False
) -> tuple[list[ModelOffer], str]:
    """What `source` offers now, and a note on what was skipped, or that this is the last good list (ADR 0159).

    One call per plugin at a time, on a daemon thread, so a hung plugin holds one thread and never blocks exit; a
    second caller waits for that call, at most `timeout`. A list got in the last few seconds is reused. With no
    good list yet, a failure is an empty list and the note says why. A model that didn't answer the last
    `hz ai access test --all` is marked unavailable, unless `raw`: the plugin's own flags alone.
    """
    offers, note = _listed(source, timeout)
    if raw or source.unanswered is None or not (unanswered := _unanswered(source.unanswered)):
        return offers, note
    return [o.model_copy(update={"available": False}) if o.id in unanswered else o for o in offers], note


def _listed(source: AiModelsSource, timeout: float) -> tuple[list[ModelOffer], str]:
    """`list_offers` without the marks of `hz ai access test --all`."""
    with _listings_lock:
        listing = _listing_of(source.adapter)
    with listing.lock:
        fresh = listing.offers is not None and not listing.problem and time.monotonic() - listing.at < LIST_TTL
        if fresh:
            return list(listing.offers or []), listing.skipped
        done = listing.done
        if done is not None and listing.offers is not None:  # a call in flight: the last good list, at once
            return list(listing.offers), "its model list is being read again; showing the last list"
        if done is None:
            done = listing.done = threading.Event()
            name = f"ai-models-{source.name}"
            threading.Thread(target=_fetch, args=(source, listing, done), name=name, daemon=True).start()
    finished = done.wait(timeout)
    with listing.lock:
        kept, skipped, problem = listing.offers, listing.skipped, listing.problem
    if not finished:
        problem = f"its model list took longer than {timeout:g}s"
    if not problem:
        return list(kept or []), skipped
    if not kept and (earlier := _kept(source.kept)):
        return earlier, f"{problem}; showing the list kept from before the restart"
    return (list(kept), f"{problem}; showing the last list") if kept else ([], problem)


_unanswered_cache: dict[Path, tuple[tuple[int, int, int], frozenset[str]]] = {}
_unanswered_lock = threading.Lock()
_mark_lock = threading.Lock()


def _unanswered(path: Path) -> frozenset[str]:
    """The ids kept in `path` as not answering, re-read only when the file changed; none when missing or corrupt."""
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as file:
            stat = os.fstat(file.fileno())
            stamp = (stat.st_ino, stat.st_mtime_ns, stat.st_size)  # replaced atomically: a new file each time
            with _unanswered_lock:
                cached = _unanswered_cache.get(path)
            if cached is not None and cached[0] == stamp:
                return cached[1]
            rows: object = json.loads(file.read(MAX_OFFERS * 210))
    except (OSError, ValueError):
        return frozenset()
    found = frozenset(
        row for row in cast("list[object]", rows if isinstance(rows, list) else []) if isinstance(row, str)
    )
    with _unanswered_lock:
        _unanswered_cache[path] = (stamp, found)
    return found


def _marked(path: Path) -> frozenset[str]:
    """The ids kept in `path` for a change: a file that can't be read refuses it, never reads as no marks.

    Raises:
        StateUnreadableError: If the file can't be read now.
    """
    ids = load(path, "The marks of the tests", _parse_ids, frozenset[str])
    _unanswered_cache.pop(path, None)
    return ids


def _parse_ids(text: str) -> frozenset[str]:
    rows: object = json.loads(text)
    if not isinstance(rows, list):
        msg = "not a list"
        raise ValueError(msg)  # noqa: TRY004 - kept as damage by `load`
    return frozenset(row for row in cast("list[object]", rows) if isinstance(row, str))


def mark_answered(
    source: AiModelsSource, model_id: str, *, answered: bool, offered: Collection[str] | None = None
) -> None:
    """Keep whether `model_id` answered a test, so every head's picker marks it; never raises (ADR 0159).

    Only a person's test calls it. A model that didn't answer is marked unavailable until a later test answers; the
    plugin's own `available=False` is never cleared by it. With `offered`, the plugin's current ids, a mark of a model
    it no longer offers is dropped. Ids only, mode 0600, replaced atomically; one writer at a time across processes,
    so a terminal's test and the daemon's never lose each other's marks.
    """
    path = source.unanswered
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _mark_lock, _locked(path.with_name(f".{path.name}.lock")):
            before = _marked(path)
            kept = before & frozenset(offered) if offered is not None else before
            after = (kept - {model_id}) if answered else (kept | {model_id})
            if after != before:
                _write_ids(path, sorted(after))
    except OSError as exc:
        log_event(logger, "ai.models.mark_failed", level=logging.WARNING, error=type(exc).__name__)
    except StateUnreadableError as refused:  # the marks stay as they are; the test's result is not kept this time
        refused_once(refused, path)


@contextlib.contextmanager
def _locked(path: Path) -> Generator[None]:
    """Hold an exclusive lock on `path`, a private lock file, across processes."""
    handle = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)  # closing releases the lock


def _write_ids(path: Path, ids: list[str]) -> None:
    """Replace `path` with `ids` as JSON, mode 0600, atomically.

    Raises:
        OSError: If it can't be written.
    """
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(json.dumps(ids))
        Path(temporary).replace(path)
    finally:
        with contextlib.suppress(OSError):
            Path(temporary).unlink(missing_ok=True)


def choose(offers: list[ModelOffer], wanted: str | None, effort: Effort | None = None) -> ModelOffer:
    """The offer hz runs: `wanted` when given, else the first that calls tools and isn't known to be unavailable.

    Raises:
        ModelUnavailableError: If `wanted` isn't offered, didn't answer when last probed or calls no tools; or, with
            nothing wanted, no offer would do.
        HeinzelError: If the model doesn't take `effort`.
    """
    usable = [o.id for o in offers if o.tools and o.available is not False]
    if wanted is None:
        if not usable:
            why = "the plugin offers no model that answers and calls tools"
            raise ModelUnavailableError(NONE_CHOSEN, [], why)
        wanted = usable[0]
    offer = next((o for o in offers if o.id == wanted), None)
    others = [i for i in usable if i != wanted]
    if offer is None:
        raise ModelUnavailableError(wanted, others, "the plugin doesn't offer it now")
    if offer.available is False:
        raise ModelUnavailableError(wanted, others, "it didn't answer when last checked")
    if not offer.tools:
        raise ModelUnavailableError(wanted, others, "it doesn't call tools, which chat and drafts need")
    if effort is not None and offer.thinking is not None and offer.efforts and effort not in offer.efforts:
        allowed = ", ".join(offer.efforts)
        msg = f"The model {wanted} doesn't take the effort {effort}; pick one of {allowed}, or none"
        raise HeinzelError(msg)
    return offer


def model_for_level(source: AiModelsSource, level: Level | None) -> ModelOffer:
    """The usable offer of `source` marked with `level`, else its first usable offer (ADR 0159).

    Usable means it calls tools and isn't marked unavailable. With several usable offers marked with `level`, the
    first, and a warning is logged; with none marked, or `level` None, the first usable offer.

    Raises:
        ModelUnavailableError: If the plugin offers no usable model.
    """
    offers, _note = list_offers(source)
    usable = [o for o in offers if o.tools and o.available is not False]
    if not usable:
        raise ModelUnavailableError(NONE_CHOSEN, [], "the plugin offers no model that answers and calls tools")
    marked = [o for o in usable if level is not None and o.level == level]
    if len(marked) > 1:
        log_event(
            logger, "ai.models.level_ambiguous", level=logging.WARNING, adapter=source.name, tier=level, n=len(marked)
        )
    return (marked or usable)[0]


def build_model(source: AiModelsSource, offer: ModelOffer) -> Any:  # noqa: ANN401 - a pydantic_ai Model
    """The plugin's ready Pydantic AI model for `offer`; building it must not call the model.

    Raises:
        HeinzelError: If the plugin fails to build it or returns something that isn't a Pydantic AI model.
    """
    from pydantic_ai.models import Model  # noqa: PLC0415 - only when a turn or a test builds one

    try:
        model: object = source.adapter.model(offer.id)
    except HeinzelError:
        raise
    except Exception as exc:  # noqa: BLE001 - a plugin's failure is a clear error, never a traceback
        detail = clean_text(f"{type(exc).__name__}: {exc}")[:DETAIL_LIMIT]
        msg = f"The plugin {source.distribution} couldn't build the model {offer.id}: {detail}"
        raise HeinzelError(msg) from None
    if not isinstance(model, Model):
        msg = (
            f"The plugin {source.distribution} returned {type(model).__name__} for {offer.id}, not a Pydantic AI model"
        )
        raise HeinzelError(msg)
    return cast("Model[Any]", model)  # type: ignore[redundant-cast]  # narrow the provider generic for Pyright


for _function in (
    model_failure,
    effort_settings,
    list_offers,
    mark_answered,
    choose,
    model_for_level,
    build_model,
):
    _function.__module__ = _PUBLISHED_MODULE
del _function
