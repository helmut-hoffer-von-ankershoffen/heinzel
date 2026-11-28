"""Bind exposed operations to ordinary and streaming REST routes."""

import inspect
from collections.abc import Callable, Coroutine, Iterable
from threading import RLock
from typing import TYPE_CHECKING, Annotated, Any, get_args, get_origin

from anyio.lowlevel import checkpoint_if_cancelled
from fastapi import Body, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute
from pydantic import ConfigDict, create_model
from pydantic.fields import FieldInfo
from starlette.types import Message

from heinzel.heads._exposure import Exposed
from heinzel.heads._presence import mark_authenticated_presence
from heinzel.heads._stream import request_person, streamed

if TYPE_CHECKING:
    from heinzel.kernel import _head_view

from heinzel.kernel import _exposure
from heinzel.kernel.ai._agent_writes import calling

UNAVAILABLE = 503
FORBIDDEN = 403
WRITE_REFUSAL = (
    "Refused: this REST server has no credential, so it runs only the reads opened to callers without a login. "
    "Serve with `hz system serve api --private` and send its bearer to run this operation."
)

# FastAPI builds TypeAdapters inside temporary process-wide warning contexts.
# Overlapping contexts can restore another thread's filters mid-construction.
# Protect only operation schema construction, not host setup or request handling.
_SCHEMA_LOCK = RLock()


def normal_body(item: Exposed) -> bool:
    """Use a normal JSON body for private POST operations."""
    return item.operation.private and item.operation.http_method == "POST"


def endpoint(
    kernel: "_head_view.HeadKernel", item: Exposed, *, body_parameters: list[inspect.Parameter] | None = None
) -> Callable[..., object]:
    """Bind public parameters, keeping opted-in private input in a strict JSON body."""
    body = normal_body(item)

    def run(response: Response, **kwargs: Any) -> object:  # noqa: ANN401 - forwarded operation kwargs
        mark_authenticated_presence(kernel, item.record.qualname)
        with calling(request_person(kernel)):
            result = kernel.invoke(item.operation, **arguments(item, kwargs, body=body))
        if item.operation.exit_code is not None and item.operation.exit_code(result):
            response.status_code = UNAVAILABLE
        return result

    response_parameter = inspect.Parameter("response", inspect.Parameter.KEYWORD_ONLY, annotation=Response)
    run.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        [*(body_parameters if body_parameters is not None else parameters(item, body=body)), response_parameter],
        return_annotation=item.returns,
    )
    run.__name__ = item.name
    return run


def bounded_body_route(limit: int) -> type[APIRoute]:
    """Limit bytes as the router reads them, including chunked requests and JSON padding."""

    class BoundedBodyRoute(APIRoute):
        def get_route_handler(self) -> Callable[[Request], Coroutine[None, None, Response]]:
            handler = super().get_route_handler()

            async def bounded(request: Request) -> Response:
                size = 0

                async def receive() -> Message:
                    nonlocal size
                    message = await request.receive()
                    if message["type"] == "http.request":
                        size += len(message.get("body", b""))
                        if size > limit:
                            raise HTTPException(status_code=413, detail="Request body too large.")
                    return message

                return await handler(Request(request.scope, receive=receive))

            return bounded

    return BoundedBodyRoute


def stream_endpoint(
    kernel: "_head_view.HeadKernel", item: Exposed, *, body_parameters: list[inspect.Parameter] | None = None
) -> Callable[..., Coroutine[None, None, StreamingResponse]]:
    """Like `endpoint`, but the answer is the operation's events as a server-sent event stream."""

    async def run(**kwargs: object) -> StreamingResponse:
        # Once launched, the operation can outlive the HTTP stream. Respect cancellation before launching it.
        await checkpoint_if_cancelled()
        return streamed(
            kernel, item.operation, arguments(item, kwargs, body=item.operation.private), module=item.record.qualname
        )

    run.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        body_parameters if body_parameters is not None else parameters(item, body=item.operation.private)
    )
    run.__name__ = f"{item.name}_stream"
    return run


def parameters(item: Exposed, *, body: bool) -> list[inspect.Parameter]:
    """Describe the operation's query fields or strict JSON body to FastAPI."""
    if not body:
        return [query_parameter(parameter) for parameter in item.parameters]
    fields: dict[str, Any] = {  # runtime function annotations become Pydantic field definitions
        parameter.name: (
            parameter.annotation,
            ... if parameter.default is inspect.Parameter.empty else parameter.default,
        )
        for parameter in item.parameters
    }
    model = create_model(f"{item.name}_Input", __config__=ConfigDict(extra="forbid"), **fields)
    return [
        inspect.Parameter(
            "_input",
            inspect.Parameter.KEYWORD_ONLY,
            annotation=Annotated[model, Body()],
            default=inspect.Parameter.empty if item.parameters else model(),
        )
    ]


def arguments(item: Exposed, values: dict[str, Any], *, body: bool) -> dict[str, Any]:
    """Unpack the validated body before passing operation arguments to the kernel."""
    if not body:
        return values
    # FastAPI's strict model refuses unknown fields; the kernel still owns operation validation and enforcement.
    return {parameter.name: getattr(values["_input"], parameter.name) for parameter in item.parameters}


def query_parameter(parameter: inspect.Parameter) -> inspect.Parameter:
    """Carry an operation argument's annotations into its query field."""
    annotation, description = parameter.annotation, None
    if get_origin(annotation) is Annotated:
        annotation, *metadata = get_args(annotation)
        description = next((m.description for m in metadata if isinstance(m, FieldInfo)), None)
    return parameter.replace(
        annotation=Annotated[annotation, Query(description=description)], kind=inspect.Parameter.KEYWORD_ONLY
    )


def refused_write(item: Exposed) -> Callable[[], JSONResponse]:
    """The endpoint of a closed operation on a head without a credential: it answers 403 and never runs it."""

    def refuse() -> JSONResponse:
        return JSONResponse(status_code=FORBIDDEN, content={"error": WRITE_REFUSAL})

    refuse.__name__ = f"{item.name}_refused"
    return refuse


def bind_routes(
    app: FastAPI, kernel: "_head_view.HeadKernel", items: Iterable[Exposed], *, authenticated: bool
) -> None:
    """Register the selected operations and their authenticated streams.

    Without a credential only reads declared `Exposure.READ_ONLY` run (bfd7): any other operation, by default every
    one, keeps its path but answers 403, outside the schema, so any caller that reaches the port (another interface,
    a proxy) can neither change nor read anything that wasn't opened to it.
    """
    from heinzel.heads import api  # noqa: PLC0415 - live historical route bindings

    for item in items:
        if not authenticated and _exposure.without_login(item.operation) is not _exposure.Exposure.READ_ONLY:
            app.router.add_api_route(
                "/" + "/".join(item.path),
                refused_write(item),
                methods=[item.operation.http_method],
                include_in_schema=False,
                operation_id=f"{item.name}_refused",
            )
            continue
        with _SCHEMA_LOCK:
            # The private body model and byte limit apply equally to the normal and streaming routes.
            limit = item.operation.request_body_limit
            route_class = api.bounded_body_route(limit) if limit is not None else None
            body_parameters = api.parameters(item, body=True) if api.normal_body(item) else None
            returns = item.returns if item.returns is not inspect.Signature.empty else None
            app.router.add_api_route(
                "/" + "/".join(item.path),
                api.endpoint(kernel, item, body_parameters=body_parameters),
                methods=[item.operation.http_method],
                summary=item.operation.summary,
                description=inspect.getdoc(item.operation.func) or "",
                response_model=returns,
                # The same result when its exit code is non-zero (doctor says DOWN), so clients can read it there too.
                responses={
                    UNAVAILABLE: {"model": returns, "description": "The result, when its exit code is non-zero."}
                }
                if item.operation.exit_code is not None and returns is not None
                else None,
                tags=[item.record.path[0]],
                operation_id=item.name,
                route_class_override=route_class,
            )
            if authenticated:  # Streams retain the authenticated call context.
                app.router.add_api_route(
                    "/stream/" + "/".join(item.path),
                    api.stream_endpoint(kernel, item, body_parameters=body_parameters),
                    methods=["POST"],
                    include_in_schema=False,
                    route_class_override=route_class,
                )


# Historical private entry points retain the implementation object identity.
_arguments = arguments
_bounded_body_route = bounded_body_route
_normal_body = normal_body
_parameters = parameters
query = query_parameter
_query = query_parameter
