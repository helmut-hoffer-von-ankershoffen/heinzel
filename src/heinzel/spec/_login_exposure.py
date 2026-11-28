"""What a head without a login does with an operation (bfd7): it runs only reads declared for it, nothing by default.

A REST server started without a credential answers whatever reaches its port, a proxy such as Tailscale Serve
included. So its exposure is typed and closed by default: an operation runs there only when it declares
`exposure=Exposure.READ_ONLY`, which only a read (`read_only=True`, not `private`) may. Being a read is not enough:
`read_only=True` is every operation's default and says nothing about who may call it. `heinzel.kernel._exposure`
stays the published path of both names.
"""

from enum import StrEnum

from heinzel.spec._published import publish_namespace as _publish_namespace


class Exposure(StrEnum):
    """What a head without a login does with an operation. `CLOSED`, the default, keeps its path but never runs it."""

    CLOSED = "closed"
    READ_ONLY = "read-only"


def without_login(operation: object) -> Exposure:
    """The exposure of `operation` on a head that has no credential: `READ_ONLY` only for a declared, private-free read.

    Everything else is `CLOSED`: no declaration (an operation of an older release included), a write, a private
    operation, or a `read_only` that is merely truthy.
    """
    declared = getattr(operation, "exposure", Exposure.CLOSED)
    read = getattr(operation, "read_only", None) is True and getattr(operation, "private", True) is False
    return Exposure.READ_ONLY if declared == Exposure.READ_ONLY and read else Exposure.CLOSED


# The kernel path stays the home of every class and function (pickles, resident processes).
_publish_namespace(globals(), "heinzel.kernel._exposure")
