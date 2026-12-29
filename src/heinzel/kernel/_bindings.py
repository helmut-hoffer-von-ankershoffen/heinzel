"""Binding capabilities to adapters, and handing requesters handles limited to what they declared (ADR 0028).

Configuration binds each capability to an adapter by name, in the `[capabilities]` table of the site, user or
`HZ_CONFIG` file or `HZ_CAPABILITIES__<CAPABILITY>` variables; a project `hz.toml` can't, because a repository someone
else controls must not decide where data goes. A requester (an operation, a job, or a module for its services, info
and health providers) gets a capability only if it declared it, and only in the modes it declared and the bound
adapter serves; `write` only in publish operations (`read_only=False`) that declared it themselves.

Not an isolation boundary: every module runs in the same process with the user's rights, and Python code can reach
an adapter's instance through introspection or import the adapter's module. Handles make intent explicit and misuse
visible in review, as `Credentials` does (ADR 0030); they don't stop a malicious plugin.

This is the published path. The declarations (`CapabilitySettings`, `Requester`, `Adapter`, `CapabilityUse`,
`Adapters`) live in `heinzel.spec._capability_bindings`; the handles, routing and fan-out in
`heinzel.services.core._capability_routing`; `Capabilities` and `CapabilityView` in
`heinzel.services.core._capabilities`. Classes and functions keep this module as their `__module__`, so pickles and
`Capabilities` stay kernel-internal here (ADR 0028), and setting a historical name here (a test's `monkeypatch`)
reaches every leaf that reads it. A published process holds this module from its own release, so it never loads
these leaves beneath it.
"""

from types import ModuleType as _ModuleType

# The kernel paths this module loaded first before the split, in the same order: `kernel._lets` must be in memory
# before `spec._basic_lets` builds its dataclasses, so their generated methods keep the published `__module__`.
from heinzel.kernel import _config as _config  # noqa: PLC0414 - load order only
from heinzel.kernel import _errors as _errors  # noqa: PLC0414 - load order only
from heinzel.kernel import _lets as _lets  # noqa: PLC0414 - load order only
from heinzel.services.core import _capabilities as _runtime
from heinzel.services.core import _capability_routing as _routing
from heinzel.services.core._capabilities import Capabilities, CapabilityView
from heinzel.spec import _capability_bindings as _declared
from heinzel.spec._capability_bindings import (
    CAPABILITIES_SECTION,
    HOWS,
    Adapter,
    Adapters,
    CapabilitySettings,
    CapabilityUse,
    How,
    Requester,
    RequesterKind,
)
from heinzel.spec._published import keep_patch_points

_LEAVES: tuple[_ModuleType, ...] = (_declared, _routing, _runtime)
_HISTORICAL = (
    "Adapter",
    "Adapters",
    "Any",
    "BaseModel",
    "CAPABILITIES",
    "CAPABILITIES_SECTION",
    "Callable",
    "Capabilities",
    "Capability",
    "CapabilitySettings",
    "CapabilityUse",
    "CapabilityView",
    "ClassVar",
    "Field",
    "Gathered",
    "HOWS",
    "HeinzelError",
    "How",
    "Iterable",
    "Iterator",
    "Literal",
    "MODES",
    "Mapping",
    "Mode",
    "ModuleSettings",
    "NO_ADAPTER",
    "NotSupportedError",
    "ProviderLet",
    "Requester",
    "RequesterKind",
    "Requirement",
    "SourceFailure",
    "TypeAdapter",
    "ValidationError",
    "_Busy",
    "_GAP",
    "_Handle",
    "_ISSUED",
    "_InFlight",
    "_Malformed",
    "_REASON",
    "_RoutedHandle",
    "_SCHEME",
    "_SHOWN",
    "_WEB",
    "_checked",
    "_failures",
    "_gather",
    "_idle",
    "_ids",
    "_interleaved",
    "_labelled",
    "_link_host",
    "_named",
    "_names",
    "_opaque",
    "_options",
    "_reason",
    "_refs",
    "_taken",
    "_told_apart",
    "_wrap",
    "cast",
    "clean_text",
    "contextvars",
    "dataclass",
    "declared_unsupported",
    "field_validator",
    "get_args",
    "get_origin",
    "get_type_hints",
    "host_of",
    "inspect",
    "itertools",
    "log_event",
    "logger",
    "logging",
    "model_validator",
    "partial",
    "re",
    "settings_parameters",
    "threading",
    "time",
)
"""Every name this module held before the split (0.9.52 to 0.9.58), and the moved helpers added since (ADR 0178)."""

# Where setting a historical name must land: every leaf that holds and reads it.
_PATCH_POINTS: dict[str, tuple[tuple[_ModuleType, str], ...]] = {
    name: tuple((leaf, name) for leaf in _LEAVES if name in vars(leaf)) for name in _HISTORICAL
}

# The object behind each other historical name, from the first leaf that holds it.
_EXPORTED: dict[str, object] = {name: vars(points[0][0])[name] for name, points in _PATCH_POINTS.items()}
_export = _EXPORTED.__getitem__
Any = _export("Any")
BaseModel = _export("BaseModel")
CAPABILITIES = _export("CAPABILITIES")
Callable = _export("Callable")
Capability = _export("Capability")
ClassVar = _export("ClassVar")
Field = _export("Field")
Gathered = _export("Gathered")
HeinzelError = _export("HeinzelError")
Iterable = _export("Iterable")
Iterator = _export("Iterator")
Literal = _export("Literal")
MODES = _export("MODES")
Mapping = _export("Mapping")
Mode = _export("Mode")
ModuleSettings = _export("ModuleSettings")
NO_ADAPTER = _export("NO_ADAPTER")
NotSupportedError = _export("NotSupportedError")
ProviderLet = _export("ProviderLet")
Requirement = _export("Requirement")
SourceFailure = _export("SourceFailure")
TypeAdapter = _export("TypeAdapter")
ValidationError = _export("ValidationError")
_Busy = _export("_Busy")
_GAP = _export("_GAP")
_Handle = _export("_Handle")
_ISSUED = _export("_ISSUED")
_InFlight = _export("_InFlight")
_Malformed = _export("_Malformed")
_REASON = _export("_REASON")
_RoutedHandle = _export("_RoutedHandle")
_SCHEME = _export("_SCHEME")
_SHOWN = _export("_SHOWN")
_WEB = _export("_WEB")
_checked = _export("_checked")
_failures = _export("_failures")
_gather = _export("_gather")
_idle = _export("_idle")
_ids = _export("_ids")
_interleaved = _export("_interleaved")
_labelled = _export("_labelled")
_link_host = _export("_link_host")
_named = _export("_named")
_names = _export("_names")
_opaque = _export("_opaque")
_options = _export("_options")
_reason = _export("_reason")
_refs = _export("_refs")
_taken = _export("_taken")
_told_apart = _export("_told_apart")
_wrap = _export("_wrap")
cast = _export("cast")
clean_text = _export("clean_text")
contextvars = _export("contextvars")
dataclass = _export("dataclass")
declared_unsupported = _export("declared_unsupported")
field_validator = _export("field_validator")
get_args = _export("get_args")
get_origin = _export("get_origin")
get_type_hints = _export("get_type_hints")
host_of = _export("host_of")
inspect = _export("inspect")
itertools = _export("itertools")
log_event = _export("log_event")
logger = _export("logger")
logging = _export("logging")
model_validator = _export("model_validator")
partial = _export("partial")
re = _export("re")
settings_parameters = _export("settings_parameters")
threading = _export("threading")
time = _export("time")

__all__ = [
    "CAPABILITIES_SECTION",
    "HOWS",
    "Adapter",
    "Adapters",
    "Capabilities",
    "CapabilitySettings",
    "CapabilityUse",
    "CapabilityView",
    "How",
    "Requester",
    "RequesterKind",
]

keep_patch_points(__name__)
