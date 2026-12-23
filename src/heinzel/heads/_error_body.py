"""The one error object every head answers a failed call with: its message, and the code the caller acts on."""

from heinzel.kernel._errors import HeinzelError, NotSupportedError, SubscriptionUsageLimitError
from heinzel.services.core._error_kind import broke


def os_words(exc: OSError) -> str:
    """What a person reads of a failed file or connection: this computer's own words, else only the kind and where.

    The error of a network library is an OSError too, and names the address it asked or what the other side said.
    """
    return str(exc) if type(exc).__module__ in {"builtins", "socket"} else f"A connection failed: {broke(exc)}."


def error_body(exc: HeinzelError, *, private: bool) -> dict[str, str]:
    """What a call answers for `exc`: its message, and the code the app acts on; the same on a stream (`error`)."""
    if private and isinstance(exc, SubscriptionUsageLimitError):
        return {"error": SubscriptionUsageLimitError.message, "code": "subscription_usage_limit"}
    if isinstance(exc, NotSupportedError):
        return {"error": str(exc), "code": "not_supported", "capability": exc.capability, "method": exc.method}
    code = getattr(exc, "code", None)
    return {"error": str(exc), **({"code": code} if isinstance(code, str) else {})}
