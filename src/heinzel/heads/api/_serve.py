"""Serving the REST head: boot, optional private credential, and the uvicorn run loop.

Every collaborator resolves through the `heinzel.heads.api` facade at call time, so historical patches of
`api.boot`, `api.build`, `api.ApiBearer` and `api.CurrentUser` keep steering a server started through `api.serve`.
"""

from collections.abc import Callable
from pathlib import Path


def serve(
    host: str = "127.0.0.1",
    port: int = 8000,
    *,
    private: bool = False,
    credential_file: Path | None = None,
    announce: Callable[[str], None] | None = None,
) -> None:
    """Boot the kernel and serve public operations, or authenticated private operations with an owner-only credential.

    Raises:
        HeinzelError: If private identity or credential storage is unsafe.
    """
    import secrets  # noqa: PLC0415 - only needed when starting a private server

    import uvicorn  # noqa: PLC0415 - only needed when serving

    from heinzel.heads import api  # noqa: PLC0415 - historical facade hooks, resolved per call

    kernel = api.boot()
    if not private:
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
