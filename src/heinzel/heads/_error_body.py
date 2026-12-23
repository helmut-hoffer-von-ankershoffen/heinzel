"""The one error object every head answers a failed call with: its message, and the code the caller acts on."""

from heinzel.kernel._errors import HeinzelError, NotSupportedError, SubscriptionUsageLimitError


def error_body(exc: HeinzelError, *, private: bool) -> dict[str, str]:
    """What a call answers for `exc`: its message, and the code the app acts on; the same on a stream (`error`)."""
    if private and isinstance(exc, SubscriptionUsageLimitError):
        return {"error": SubscriptionUsageLimitError.message, "code": "subscription_usage_limit"}
    if isinstance(exc, NotSupportedError):
        return {"error": str(exc), "code": "not_supported", "capability": exc.capability, "method": exc.method}
    code = getattr(exc, "code", None)
    return {"error": str(exc), **({"code": code} if isinstance(code, str) else {})}
