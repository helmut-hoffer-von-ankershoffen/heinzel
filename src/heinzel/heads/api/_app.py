"""REST application factory with public compatibility hooks."""

from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from heinzel.heads._route_schema import serialize_routes
from heinzel.heads.api._auth import ApiBearer
from heinzel.kernel import HeinzelError

if TYPE_CHECKING:
    from heinzel.kernel._head_view import HeadKernel
else:
    from heinzel.kernel import _kernel

    HeadKernel = getattr(_kernel, "HeadKernel", _kernel.Kernel)


def build(  # noqa: PLR0913 - the head, where it listens and its credential, all by keyword
    kernel: HeadKernel,
    *,
    port: int | None = None,
    allowed_hosts: Iterable[str] = (),
    allowed_origins: frozenset[str] | Callable[[], frozenset[str]] = frozenset(),
    head: str = "api",
    token: str | None = None,
    docs: bool = True,
    accept: Callable[[str], str | None] | None = None,
    credentials: ApiBearer | None = None,
    audience: str | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> FastAPI:
    """A FastAPI app with one endpoint per exposed operation, answering only local, same-origin requests.

    Args:
        kernel: The kernel whose operations become endpoints.
        port: The port it listens on; a request naming another port is refused. Any port when None.
        allowed_hosts: Host names to answer besides localhost, 127.0.0.1 and [::1].
        allowed_origins: Exact canonical HTTPS reverse-proxy origins, supplied explicitly by the authenticated web head.
        head: Whose operations to expose: `api`, or `web` for the web head, which sets a `token` too.
        token: When set, every request must carry it as `Authorization: Bearer <token>`.
        docs: Serve the interactive docs at `/docs`; they load scripts from a CDN, which the web head's CSP forbids.
        accept: With a `token`, which other bearer token is accepted too (the web head's device tokens): it returns
            the device's id, or None. A request records what it carried in `request.state.auth` (`session` or
            `device`) and, for a device, its id in `request.state.device`.
        credentials: A dedicated expiring private-API bearer; requires its exact server audience.
        audience: The identity of this server, independent of caller-supplied headers.
        clock: The trusted clock for credential expiry checks.

    Raises:
        HeinzelError: If a private head has no credential or a credential has no server audience.
    """
    from heinzel.heads import api  # noqa: PLC0415 - historical facade bindings

    api.check_credentials(head, token, credentials, audience)
    selected = api.API_PRIVATE if credentials is not None and head == "api" else head
    user = kernel.resolve(api.CurrentUser)
    api.bind_served_tools(kernel)
    app = api.FastAPI(
        title="Heinzelmännchen",
        version=api.__version__,
        description=(
            "Durable agents accelerating product teams, like the little elves from Cologne. "
            "Every endpoint is also a `hz` command."
        ),
        docs_url="/docs" if docs and credentials is None else None,
        redoc_url="/redoc" if docs and credentials is None else None,
        # Middleware verifies the credential; this dependency describes its header in authenticated OpenAPI.
        dependencies=[api.Depends(api.HTTPBearer(auto_error=False, scheme_name="PrivateApiBearer"))]
        if credentials is not None
        else [],
    )
    serialize_routes(app)  # its routes build one at a time with any other app's in this process
    api.bind_authentication(
        app,
        user,
        port=port,
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
        head=head,
        token=token,
        accept=accept,
        credentials=credentials,
        audience=audience,
        clock=clock,
    )

    api.bind_error_handlers(app, private=head == "web" or selected == api.API_PRIVATE)
    api.bind_routes(
        app, kernel, api.exposed(kernel, selected), authenticated=token is not None or credentials is not None
    )
    return app


def error_response(exc: HeinzelError, *, private: bool) -> JSONResponse:
    """Render an operation error with the selected disclosure policy."""
    from heinzel.heads import api  # noqa: PLC0415 - live historical error renderer

    return JSONResponse(status_code=400, content=api.error_body(exc, private=private))


async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:  # noqa: ARG001 - FastAPI
    """FastAPI's 422 without the refused `input` and `ctx`: a refused body may be a secret, e.g. an overlong API key."""
    detail = [
        {"type": str(error.get("type", "")), "loc": list(error.get("loc", ())), "msg": str(error.get("msg", ""))}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": detail})


# Historical private entry points retain the implementation object identity.
_error_response = error_response
_invalid_request = invalid_request
