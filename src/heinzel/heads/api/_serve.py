"""Serving the REST head: boot, optional private credential, and the uvicorn run loop.

Every collaborator resolves through the `heinzel.heads.api` facade at call time, so historical patches of
`api.boot`, `api.build`, `api.ApiBearer` and `api.CurrentUser` keep steering a server started through `api.serve`.
"""

import ipaddress
from collections.abc import Callable, Iterable
from pathlib import Path

from heinzel.services.install._bytecode import keep_out_of_tool

LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})
UNAUTHENTICATED_EXPOSURE = (
    "without a credential the REST head stays on this computer, but {what}. "
    "Use `hz system serve api --private`, or listen on 127.0.0.1 with no api_allowed_hosts."
)


def loopback(host: str) -> bool:
    """Whether `host` is an interface only this computer reaches (localhost, 127.0.0.0/8, ::1)."""
    name = host.strip().lower()
    if name in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(name.strip("[]")).is_loopback
    except ValueError:
        return False


def exposure_refusal(host: str, allowed_hosts: Iterable[str]) -> str | None:
    """Why a server without a credential must not start, or None (bfd7).

    A non-loopback interface, or a configured host name (a proxy such as Tailscale Serve forwards those), lets other
    computers reach operations nobody authenticated.
    """
    if not loopback(host):
        return UNAUTHENTICATED_EXPOSURE.format(what=f"--host {host} is reachable from other computers")
    if names := sorted({name.strip().lower() for name in allowed_hosts if name.strip()} - LOOPBACK_NAMES):
        return UNAUTHENTICATED_EXPOSURE.format(what=f"api_allowed_hosts names {', '.join(names)}")
    return None


def serve(
    host: str = "127.0.0.1",
    port: int = 8000,
    *,
    private: bool = False,
    credential_file: Path | None = None,
    announce: Callable[[str], None] | None = None,
) -> None:
    """Boot the kernel and serve public operations, or authenticated private operations with an owner-only credential.

    Without `private` it listens only on a loopback interface with no extra host names, and serves reads only.

    Raises:
        HeinzelError: If private identity or credential storage is unsafe, or a server without a credential would be
            reachable from other computers.
    """
    import secrets  # noqa: PLC0415 - only needed when starting a private server

    import uvicorn  # noqa: PLC0415 - only needed when serving

    from heinzel.heads import api  # noqa: PLC0415 - historical facade hooks, resolved per call

    kernel = api.boot()
    keep_out_of_tool(kernel)
    if not private:
        if (problem := exposure_refusal(host, kernel.settings.api_allowed_hosts)) is not None:
            raise api.HeinzelError(problem)
        uvicorn.run(api.build(kernel, port=port, allowed_hosts=kernel.settings.api_allowed_hosts), host=host, port=port)
        return
    audience = f"hz-private-api:{secrets.token_hex(16)}"
    credential = api.ApiBearer.issue(kernel.resolve(api.CurrentUser).owner(), audience)
    destination = (
        credential_file or kernel.resolve(api.CurrentUser).directory.parent / "api" / f"{credential.credential_id}.json"
    )
    credential.write(destination)
    if announce is not None:
        announce(f"Private API credential saved to {destination}; expires {credential.expires_at.isoformat()}")
    app = api.build(
        kernel,
        port=port,
        allowed_hosts=kernel.settings.api_allowed_hosts,
        credentials=credential,
        audience=audience,
    )
    uvicorn.run(app, host=host, port=port)
