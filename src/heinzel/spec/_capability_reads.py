"""Public, read-only schemas for the kernel's declared capability protocol methods.

The function of `heinzel.kernel.ai._capability_schema`, which stays its published path: it keeps that `__module__` and
reads `CAPABILITIES` and `_MAX_SCHEMA_BYTES` there at call time when that module is loaded, so setting one there (a
test's `monkeypatch`) still applies.
"""

import hashlib
import inspect
import json
import sys
from typing import Any, cast, get_type_hints

from pydantic import ConfigDict, TypeAdapter, create_model

from heinzel.spec._capability_types import CAPABILITIES
from heinzel.spec._errors import HeinzelError

_PUBLISHED_MODULE = "heinzel.kernel.ai._capability_schema"
MAX_SCHEMA_BYTES = 16_000
"""The largest canonical schema, in bytes, a read may have; `_MAX_SCHEMA_BYTES` on the published path."""


def _published[T](name: str, default: T) -> T:
    """`name` on the published path when that module is loaded, else `default`: read on every call."""
    published = sys.modules.get(_PUBLISHED_MODULE)
    return default if published is None else cast("T", vars(published).get(name, default))


def capability_read_schema(capability: str, method: str) -> tuple[dict[str, Any], str]:
    """Return the actual read protocol input schema and its canonical identity, without granting access.

    Raises:
        HeinzelError: If the capability method is not a safely describable read.
        ValueError: Invalid protocol metadata is converted to a safe error.
    """
    spec = _published("CAPABILITIES", CAPABILITIES).get(capability)
    if spec is None or spec.methods.get(method) != "read":
        msg = "The selected capability method is not an available read"
        raise HeinzelError(msg)
    try:
        function = getattr(spec.protocol, method)
        signature = inspect.signature(function)
        hints = get_type_hints(function)
        fields: dict[str, Any] = {}
        for name, parameter in signature.parameters.items():
            if name == "self":
                continue
            if parameter.kind not in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY):
                raise ValueError  # noqa: TRY301
            default = ... if parameter.default is inspect.Parameter.empty else parameter.default
            fields[name] = (hints[name], default)
        model = create_model("CapabilityRead", __config__=ConfigDict(extra="forbid"), **fields)
        schema = TypeAdapter(model).json_schema(mode="validation")
        encoded = json.dumps(schema, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        if len(encoded) > _published("_MAX_SCHEMA_BYTES", MAX_SCHEMA_BYTES):
            raise ValueError  # noqa: TRY301
        digest = hashlib.sha256(b"hz-approval-arguments-v1\0" + encoded).hexdigest()
    except Exception:  # noqa: BLE001 - never expose protocol or schema diagnostics
        msg = "The selected capability read schema is unavailable"
        raise HeinzelError(msg) from None
    return schema, digest


capability_read_schema.__module__ = _PUBLISHED_MODULE

__all__ = ["MAX_SCHEMA_BYTES", "capability_read_schema"]
