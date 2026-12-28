"""Capability handles at runtime (ADR 0028, 0161): one adapter's granted methods, or several adapters' reads at once.

A requester's handle wraps only the methods of the modes it was granted; a capability several adapters serve routes a
call that names an item to the adapter that gave it out, and fans a read out to every adapter, merged (`Gathered`).
`heinzel.kernel._bindings` stays the published path: every class and function keeps it as its `__module__`, and
setting a historical name there (a test's `monkeypatch`) reaches this module.
"""

import contextvars
import inspect
import itertools
import logging
import re
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from functools import partial
from operator import attrgetter
from typing import TYPE_CHECKING, Any, cast, get_args, get_origin, get_type_hints

from pydantic import BaseModel, TypeAdapter, ValidationError

from heinzel.services.core import _activity_recorder as activity
from heinzel.services.core._logging import log_event
from heinzel.spec._capability_bindings import Adapter, CapabilityUse, Requester
from heinzel.spec._capability_types import Capability, Mode, declared_unsupported, grown_keywords
from heinzel.spec._documents import Gathered, SourceFailure
from heinzel.spec._errors import HeinzelError, NotSupportedError
from heinzel.spec._lets import host_of
from heinzel.spec._published import publish_namespace as _publish_namespace
from heinzel.spec._text import clean_text, display_name

if TYPE_CHECKING:
    from heinzel.services.core._capabilities import Capabilities

logger = logging.getLogger("heinzel.kernel._bindings")
"""The historical logger: log lines keep the published module's name."""

_SHOWN = 80
"""Characters of a reference repeated in a routing error."""
_REASON = 300
"""Characters of an adapter's error repeated as the reason it failed in a read asked of several."""
_GAP = object()


class _Handle:
    """A requester's view of an adapter: wrappers around the capability's methods in the granted modes, nothing else.

    It holds no reference to the adapter as an attribute, and its methods are plain functions, not bound methods.
    Their closures still reach the adapter, and for a reader's handle the kernel's `Capabilities`, which builds it on
    the first call: introspection reaches both, which is why this is no isolation boundary (module docstring).
    """

    __slots__ = ("_allowed", "_denied", "_label")

    def __init__(self, allowed: dict[str, Callable[..., Any]], denied: dict[str, str], label: str) -> None:
        self._allowed = allowed
        self._denied = denied
        self._label = label

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 - a protocol method
        if name in self._allowed:
            return self._allowed[name]
        if name in self._denied:
            raise HeinzelError(self._denied[name])
        msg = f"{self._label} has no method {name!r}"
        raise AttributeError(msg)

    def __repr__(self) -> str:
        return f"<{self._label}>"


def _labelled(value: object, source: str) -> object:
    """`value` with `source` set, if it is a model with a `source` field such as `Document`; else `value` itself."""
    if isinstance(value, BaseModel) and "source" in type(value).model_fields:
        return value.model_copy(update={"source": source})
    return value


def _named(value: object, source: str, fields: frozenset[str], title: str) -> object:
    """`value` with every id it holds in `fields`, however deep, as `source:id` (ADR 0200).

    An `account` its adapter left empty, for it reads only one, is the connector's `title`: beside another connector
    nobody would see whose it is.
    """
    if isinstance(value, list):
        return [_named(each, source, fields, title) for each in cast("list[object]", value)]
    if not fields or not isinstance(value, BaseModel):
        return value
    changed: dict[str, object] = {}
    for name in type(value).model_fields:
        held = getattr(value, name)
        if name == "account" and not held:
            changed[name] = title
        elif isinstance(held, str):
            if name in fields:
                changed[name] = f"{source}:{held}"
        elif isinstance(held, (BaseModel, list)):
            changed[name] = _named(cast("object", held), source, fields, title)
    return value.model_copy(update=changed)


def _failures(outcome: object) -> list[SourceFailure]:
    """Who an adapter itself could not read, such as one of several accounts (ADR 0200)."""
    given: object = getattr(outcome, "failures", None)
    if not isinstance(outcome, list) or not isinstance(given, list):
        return []
    return [
        SourceFailure(source=clean_text(each.source)[:_SHOWN], reason=clean_text(each.reason)[:_REASON])
        for each in cast("list[object]", given)
        if isinstance(each, SourceFailure)
    ]


def _told_apart(
    results: list[tuple[str, list[object]]], failures: list[tuple[str, SourceFailure]], titles: Mapping[str, str]
) -> tuple[list[tuple[str, list[object]]], list[SourceFailure]]:
    """Two connectors may each have an account called Family: then each says of which connector it is."""
    holders: dict[str, set[str]] = {}
    for name, items in results:
        for item in items:
            holders.setdefault(str(getattr(item, "account", "")).casefold(), set()).add(name)
    for name, failure in failures:
        holders.setdefault(failure.source.casefold(), set()).add(name)
    shared = {account for account, names in holders.items() if len(names) > 1}

    def full(name: str, account: str) -> str:
        return f"{account} ({titles[name]})" if account.casefold() in shared else account

    def apart(name: str, item: object) -> object:
        account: object = getattr(item, "account", None)
        if not isinstance(item, BaseModel) or not isinstance(account, str) or account.casefold() not in shared:
            return item
        return item.model_copy(update={"account": full(name, account)})

    told = [(name, [apart(name, item) for item in items]) for name, items in results]
    return told, [each.model_copy(update={"source": full(name, each.source)}) for name, each in failures]


class _Busy(Exception):  # noqa: N818 - an outcome, not an error anyone raises
    """An adapter still working on as many earlier calls as it may have at once."""


class _InFlight:
    """How many fan-out calls each adapter has running, capped, so a stuck adapter can't pile up threads (ADR 0161)."""

    def __init__(self, cap: int) -> None:
        self._cap = cap
        self._running: dict[str, int] = {}
        self._lock = threading.Lock()

    def take(self, name: str) -> bool:
        """Count one more call of `name`, unless it already has `cap` running."""
        with self._lock:
            if self._running.get(name, 0) >= self._cap:
                return False
            self._running[name] = self._running.get(name, 0) + 1
            return True

    def give(self, name: str) -> None:
        """Count one call of `name` less."""
        with self._lock:
            self._running[name] -= 1


def _gather(
    calls: Mapping[str, Callable[[], object]], timeout: float, in_flight: _InFlight
) -> list[tuple[str, object | BaseException]]:
    """Run `calls` at once, each in a daemon thread with the caller's context; what each returned or raised, in order.

    One that hasn't finished after `timeout` seconds yields a `TimeoutError`; its thread is left behind, as a daemon,
    so a hanging adapter neither holds the caller nor keeps the process alive. An adapter with as many calls still
    running as `in_flight` allows gets no new thread and yields `_Busy`: threads stay bounded per adapter.
    """
    outcomes: dict[str, object | BaseException] = {}
    done = threading.Condition()

    def run(name: str, call: Callable[[], object]) -> None:
        try:
            outcome: object | BaseException = call()
        except BaseException as exc:  # noqa: BLE001 - reported per adapter, never raised into the caller
            outcome = exc
        finally:
            in_flight.give(name)
        with done:
            outcomes[name] = outcome
            done.notify_all()

    for name, call in calls.items():
        if not in_flight.take(name):
            outcomes[name] = _Busy()
            continue
        context = contextvars.copy_context()
        threading.Thread(target=context.run, args=(run, name, call), name=f"fan-out-{name}", daemon=True).start()
    deadline = time.monotonic() + timeout
    with done:
        while len(outcomes) < len(calls) and (left := deadline - time.monotonic()) > 0:
            done.wait(left)
        return [(name, outcomes.get(name, TimeoutError())) for name in calls]


def _reason(name: str, outcome: BaseException, method: str, timeout: float) -> str:
    """Why an adapter gave nothing, for people: its own message only for a `HeinzelError`, which is written for them."""
    if isinstance(outcome, NotSupportedError):
        return f"can't {method.replace('_', ' ')}"
    if isinstance(outcome, TimeoutError):
        return f"didn't answer within {timeout:g} s"
    if isinstance(outcome, _Busy):
        return "still busy with earlier requests"
    if isinstance(outcome, _Malformed):
        return f"answered in a shape {method.replace('_', ' ')} doesn't return"
    if isinstance(outcome, HeinzelError):
        return clean_text(str(outcome))[:_REASON]
    # Never the message of an unexpected error: it may repeat a URL with a token in it, as `hosts_of` says.
    log_event(logger, "kernel.fan_out.failed", level=logging.WARNING, adapter=name, error=type(outcome).__name__)
    return f"failed ({type(outcome).__name__})"


def _interleaved(results: list[tuple[str, list[object]]]) -> list[object]:
    """The adapters' results taken in turns, first of each, then second of each, in binding order: stable and fair."""
    merged: list[object] = []
    for row in itertools.zip_longest(*(items for _, items in results), fillvalue=_GAP):
        merged.extend(item for item in row if item is not _GAP)
    return merged


class _Malformed(HeinzelError):  # noqa: N818 - an outcome, raised only as one adapter's failure
    """An adapter answered a fan-out read with something its protocol method doesn't return.

    A `HeinzelError`, so one adapter serving alone fails its call with this message, never with a validation error
    of the whole result; in a fan-out it is that adapter's failure only (ADR 0161).
    """


def _checked(capability: Capability, method: str, outcome: object) -> list[object] | _Malformed:
    """`outcome` as the protocol method's list, validated item by item; `_Malformed` if it isn't one (ADR 0161).

    Strict: a string, a mapping or any other iterable is not a list, and is never read item by item; an item must be
    an instance of the item type, never a mapping that could be read as one.
    """
    hint: Any = get_type_hints(getattr(capability.protocol, method)).get("return", list[object])
    item: object = get_args(hint)[0] if get_origin(hint) is list and get_args(hint) else object
    try:
        validated = list(cast("Iterable[object]", TypeAdapter(hint).validate_python(outcome, strict=True)))
    except (ValidationError, TypeError):
        validated = None
    if validated is None or (
        isinstance(item, type) and not all(isinstance(each, item) for each in cast("list[object]", outcome))
    ):
        return _Malformed(f"answered in a shape {method.replace('_', ' ')} doesn't return")
    return validated


class _RoutedHandle:
    """A requester's view of several adapters of one capability (ADR 0161).

    A method on one item goes to the adapter it belongs to (`Capabilities.pick`); a list read is asked of all of them
    at once and merged (`Gathered`); a read of several items asks each for its own; any other method goes to the first
    bound that serves its mode. Each adapter is reached through its own `_Handle`, so modes and refusals are those of
    one adapter.
    """

    __slots__ = ("_capabilities", "_capability", "_handles", "_modes", "_refusals")

    def __init__(
        self,
        capabilities: "Capabilities",
        capability: Capability,
        handles: Mapping[str, tuple[Adapter, "_Handle"]],
        refusals: "_Handle",
        modes: frozenset[Mode],
    ) -> None:
        self._capabilities = capabilities
        self._capability = capability
        self._handles = dict(handles)
        self._refusals = refusals
        self._modes = modes

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 - a protocol method
        mode = self._capability.handle_methods.get(name)
        if mode is None or mode not in self._modes:
            return getattr(self._refusals, name)
        if name in self._capability.batches:
            return partial(self._batched, name)
        if name in self._capability.fan_out:
            return partial(self._fan_out, name)
        if name in self._capability.routes:
            return partial(self._routed, name)
        return getattr(self._handles[self._first(mode)][1], name)

    def _first(self, mode: Mode) -> str:
        """The first bound adapter that serves `mode`; the first of all if none does, for its refusal."""
        serving = (name for name, (adapter, _) in self._handles.items() if mode in adapter.let.modes)
        return next(serving, next(iter(self._handles)))

    def __repr__(self) -> str:
        return f"<{self._capability.name} through {', '.join(self._handles)}>"

    def _routed(self, method: str, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - forwards the protocol method
        capability = self._capability
        mode = capability.handle_methods[method]
        parameter, _, inner = capability.routes[method].partition(".")
        declared = capability.optional_reads.get(method) or getattr(capability.protocol, method)
        bound = inspect.signature(declared).bind(None, *args, **kwargs)
        whole = bound.arguments.get(parameter)
        ref: object = getattr(whole, inner, None) if inner else whole
        if inner and ref is None:
            name = self._first(mode)
            return self._given(name, getattr(self._handles[name][1], method)(*args, **kwargs))
        if not isinstance(ref, str):
            msg = f"{capability.name}.{method} needs {parameter} as text, to know which connector holds it"
            raise HeinzelError(msg)
        name, local = self._capabilities.pick(capability.name, ref, self._handles)
        adapter, handle = self._handles[name]
        if mode not in adapter.let.modes:
            msg = f"{name} serves {capability.name} only to {', '.join(sorted(adapter.let.modes))}; it can't {method}."
            raise HeinzelError(msg)
        if capability.ids:  # another id of the same item, such as the message a draft was seen with
            for key, value in bound.arguments.items():
                if isinstance(value, str):
                    bound.arguments[key] = value.removeprefix(f"{name}:")
        bound.arguments[parameter] = cast("BaseModel", whole).model_copy(update={inner: local}) if inner else local
        result = getattr(handle, method)(*bound.args[1:], **bound.kwargs)
        # An id that names its connector needs no memory, and without its name it may be another's too.
        self._capabilities.remember(capability.name, (*(() if capability.ids else (local,)), *_refs(result)), name)
        return self._given(name, result)

    def _given(self, name: str, result: object) -> object:
        """`result` of the adapter `name` as a requester gets it: with its source, and ids that name it."""
        return _named(_labelled(result, name), name, self._capability.ids, self._title(name))

    def _title(self, name: str) -> str:
        """The adapter `name` as people know its connector, where what it gives names accounts; else its own name."""
        return display_name(name) if self._capability.ids else name

    def _batched(self, method: str, *args: Any, **kwargs: Any) -> object:  # noqa: ANN401 - as the protocol method
        """Ask each adapter for its own of the items at once; what came, in the order asked.

        A list, or where the read answers by the item's id, such as the files of each mail, a dict of that.

        Raises:
            NotSupportedError: If one of them has no such read, so the caller reads one after the other.
            HeinzelError: If no item could be read, with every adapter's reason.
        """
        capability = self._capability
        parameter = capability.batches[method]
        kind = dict if get_origin(get_type_hints(capability.optional_reads[method]).get("return")) is dict else list
        bound = inspect.signature(capability.optional_reads[method]).bind(None, *args, **kwargs)
        items: list[str] = bound.arguments[parameter]
        places = [self._capabilities.pick(capability.name, item, self._handles) for item in dict.fromkeys(items)]
        asked: dict[str, list[str]] = {}
        for name, local in places:
            asked.setdefault(name, []).append(local)
        calls: dict[str, Callable[[], object]] = {}
        for name, own in asked.items():
            bound.arguments[parameter] = own
            calls[name] = partial(getattr(self._handles[name][1], method), *bound.args[1:], **bound.kwargs)
        seconds = bound.arguments.get("seconds")
        timeout = max(self._capabilities.fan_out_timeout, seconds if isinstance(seconds, (int, float)) else 0.0)
        found: dict[str, object] = {}
        failed: list[str] = []
        for name, outcome in _gather(calls, timeout, self._capabilities.in_flight):
            if isinstance(outcome, NotSupportedError):
                raise outcome
            if isinstance(outcome, BaseException) or not isinstance(outcome, kind):
                why = (
                    outcome if isinstance(outcome, BaseException) else _Malformed(f"answered without a {kind.__name__}")
                )
                failed.append(f"{self._title(name)}: {_reason(name, why, method, timeout)}")
                continue
            if isinstance(outcome, dict):  # what it holds has ids within the item only, so they stay as they are
                found.update({f"{name}:{item}": each for item, each in cast("dict[str, object]", outcome).items()})
                continue
            for each in cast("list[object]", outcome):
                given = self._given(name, each)
                found.update(dict.fromkeys(_ids(given, capability.ids), given))
        if failed and not found:
            msg = f"No {capability.name} connector could {method.replace('_', ' ')}: {'; '.join(failed)}."
            raise HeinzelError(msg)
        held = [key for name, local in places if (key := f"{name}:{local}") in found]
        return {key: found[key] for key in held} if kind is dict else [found[key] for key in held]

    def _fan_out(self, method: str, *args: object, **kwargs: object) -> Gathered[object]:
        capability = self._capability
        timeout = self._capabilities.fan_out_timeout
        calls = {name: partial(getattr(handle, method), *args, **kwargs) for name, (_, handle) in self._handles.items()}
        results: list[tuple[str, list[object]]] = []
        failures = [
            (name, SourceFailure(source=self._title(name), reason=f"{name} is switched on for this, but {why}"))
            for name, why in self._capabilities.absent(capability.name)
        ]
        for name, outcome in _gather(calls, timeout, self._capabilities.in_flight):
            checked = outcome if isinstance(outcome, BaseException) else _checked(capability, method, outcome)
            if isinstance(checked, BaseException):
                why = _reason(name, checked, method, timeout)
                failures.append((name, SourceFailure(source=self._title(name), reason=why)))
                continue
            failures += [(name, failure) for failure in _failures(outcome)]
            items = [self._given(name, item) for item in checked]
            self._capabilities.remember(capability.name, (ref for item in items for ref in _refs(item)), name)
            results.append((name, items))
        titles = {name: self._title(name) for name in self._capabilities.bindings(capability.name)[0]}
        results, told = (
            _told_apart(results, failures, titles) if capability.ids else (results, [f for _, f in failures])
        )
        if not results:
            reasons = "; ".join(f"{failure.source}: {failure.reason}" for failure in told)
            msg = f"No {capability.name} connector could {method.replace('_', ' ')}: {reasons}."
            raise HeinzelError(msg)
        merged = _interleaved(results)
        if capability.ordered_by:
            merged.sort(key=attrgetter(capability.ordered_by))
        bound = inspect.signature(getattr(capability.protocol, method)).bind(None, *args, **kwargs)
        limit = bound.arguments.get("limit")
        if isinstance(limit, int) and not isinstance(limit, bool) and limit >= 0:
            merged = merged[:limit]
        return Gathered(merged, told)


_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")
_WEB = frozenset({"http", "https"})


def _link_host(ref: str, capability: str) -> str | None:
    """The host of `ref` if it is a link, None if it is an id (ADR 0161).

    Strict where browsers and Python's parser disagree: only `http` and `https`, written `scheme://host`, with no user
    information, no backslash, no percent escape or whitespace in the host part and no tab or newline anywhere; such a
    link is refused rather than routed by a host a browser wouldn't open.

    Raises:
        HeinzelError: If `ref` has another scheme, or is a link of a form that can't be routed safely.
    """
    scheme = _SCHEME.match(ref)
    if scheme is None:
        return None
    if scheme.group(1).lower() not in _WEB:
        msg = (
            f"Only http and https links open {capability}, not {scheme.group(1).lower()}: ones; for an id with a "
            f"colon, name the connector first, e.g. <connector>:{clean_text(ref)[:_SHOWN]}."
        )
        raise HeinzelError(msg)
    after = ref[scheme.end() :]
    authority = after[2:].split("/", 1)[0].split("?", 1)[0].split("#", 1)[0] if after.startswith("//") else ""
    host = host_of(f"https://{authority}") if authority else None
    unsafe = any(c in authority for c in "@\\%") or any(c.isspace() for c in ref) or "\\" in ref
    if host is None or unsafe:
        msg = f"{clean_text(ref)[:_SHOWN]!r} is not a link that can be opened safely: pass it as https://host/path."
        raise HeinzelError(msg)
    return host


def _opaque(ref: str, capability: str) -> None:
    """Refuse an id that a connector could read as a link or a path: an id goes to a connector as it is (ADR 0161).

    Raises:
        HeinzelError: If `ref` holds whitespace, a control character, a backslash or `://`, or starts with `//`.
    """
    if (
        not ref
        or "://" in ref
        or ref.startswith("//")
        or "\\" in ref
        or any(c.isspace() or not c.isprintable() for c in ref)
    ):
        msg = (
            f"{clean_text(ref)[:_SHOWN]!r} is neither an http or https link nor a plain {capability} id: pass the "
            "link alone, or an id without spaces, backslashes or `://`."
        )
        raise HeinzelError(msg)


def _refs(value: object) -> tuple[str, ...]:
    """The references a result carries, its `ref` and `url`, to route a later call naming one of them."""
    return tuple(ref for field in ("ref", "url") if isinstance(ref := getattr(value, field, None), str))


def _ids(value: object, fields: frozenset[str]) -> list[str]:
    """The ids `value` itself or what it is about goes by, such as a mail with its text."""
    if not isinstance(value, BaseModel):
        return []
    held = [getattr(value, name) for name in type(value).model_fields]
    inner = [getattr(each, "id", None) for each in held if isinstance(each, BaseModel)]
    return [each for each in (getattr(value, "id", None), *inner) if "id" in fields and isinstance(each, str)]


def _taken(capability: Capability, name: str, method: Callable[..., Any], kwargs: dict[str, Any]) -> dict[str, Any]:
    """`kwargs` as `method` takes them: a keyword the contract grew by that it doesn't take is left out (ADR 0178).

    Only when the call passes the protocol's default for it; any other value would be lost, so the call is refused.

    Raises:
        NotSupportedError: If such a keyword carries a value of its own.
    """
    grown = grown_keywords(capability, name) & kwargs.keys()
    if not grown:
        return kwargs
    taken = inspect.signature(method).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in taken.values()):
        return kwargs
    defaults = inspect.signature(getattr(capability.protocol, name)).parameters
    missing = sorted(grown - taken.keys())
    for keyword in missing:
        if kwargs[keyword] != defaults[keyword].default:
            raise NotSupportedError(capability.name, name, f"it takes no {keyword}")
    return {key: value for key, value in kwargs.items() if key not in missing}


def _wrap(
    instance: Callable[[], object],
    capability: Capability,
    name: str,
    source: str | None = None,
    plugin: str | None = None,
) -> Callable[..., Any]:
    """The handle's `name` method: calls the adapter and charges its CPU time to the connector (ADR 0184)."""
    connector = source or capability.name

    def call(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - forwards the protocol method
        if (clicked := activity.clicked()) is not None:
            msg = (
                f"{clicked} can't use {capability.name}.{name}: a click may touch only its own plugin's data "
                f"(no service, thread or lazy result)."
            )
            raise HeinzelError(msg)
        with activity.label("connector", connector, plugin):
            return _call(*args, **kwargs)

    def _call(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - forwards the protocol method
        adapter = instance()
        method = getattr(adapter, name, None)
        if name in declared_unsupported(adapter, capability) or not callable(method):
            # Declared unsupported (ADR 0159), or an optional method it leaves out (ADR 0161).
            raise NotSupportedError(capability.name, name)
        result = method(*args, **_taken(capability, name, method, kwargs))
        if source is None or not capability.multiple:
            return result
        # The core says where a result came from, never the adapter (ADR 0161): one serving alone is labelled too.
        if name in capability.fan_out:
            checked = _checked(capability, name, result)
            if isinstance(checked, _Malformed):
                checked.args = (f"The {capability.name} connector {source} {checked}.",)
                raise checked
            return Gathered((_labelled(item, source) for item in checked), _failures(result))
        return _labelled(result, source)

    # Not functools.wraps: it would set __wrapped__ to the bound method and with it the adapter.
    call.__name__ = name
    call.__qualname__ = f"{capability.protocol.__name__}.{name}"
    call.__doc__ = (capability.optional_reads.get(name) or getattr(capability.protocol, name)).__doc__
    return call


def _idle(rows: list[tuple[Requester, CapabilityUse]]) -> set[Requester]:
    """Requesters of modules that only provide adapters, none of which serves a requester that is needed itself."""
    idle = {requester for requester, _ in rows if requester.serves}
    while True:
        used = {(use.capability, use.adapter) for requester, use in rows if requester not in idle}
        still = {requester for requester in idle if not used.intersection(requester.serves)}
        if still == idle:
            return idle
        idle = still


# What `heinzel.services.core._capabilities` and the published path take from here.
__all__ = [
    "_SCHEME",
    "_SHOWN",
    "_WEB",
    "_Handle",
    "_InFlight",
    "_RoutedHandle",
    "_idle",
    "_link_host",
    "_opaque",
    "_wrap",
]

# The kernel path stays the home of every class and function (pickles, resident processes).
_publish_namespace(globals(), "heinzel.kernel._bindings")
