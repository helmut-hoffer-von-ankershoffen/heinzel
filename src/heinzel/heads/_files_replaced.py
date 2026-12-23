"""What an HTTP head answers once an update has replaced the files its process still had to load."""

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from heinzel.heads._error_body import error_body
from heinzel.services.install._replaced_files import RestartingError, answering

RESTARTING_STATUS = 503


def answer_replaced_files(app: FastAPI) -> None:
    """Answer 503 with the reason; any other import error stays the bug it is."""

    @app.exception_handler(RestartingError)
    async def restarting(request: object, exc: RestartingError) -> JSONResponse:  # noqa: ARG001 - FastAPI signature
        return JSONResponse(status_code=RESTARTING_STATUS, content=error_body(exc, private=False))

    @app.exception_handler(ImportError)
    async def not_found(request: object, exc: ImportError) -> JSONResponse:
        try:
            with answering():
                raise exc
        except RestartingError as answer:
            return await restarting(request, answer)
