"""Build FastAPI routes one at a time across threads.

FastAPI builds each parameter's TypeAdapter inside `warnings.catch_warnings()`, which swaps the process-wide warning
filters. When two threads build routes at once (two web apps in one process), one thread's exit restores filters
under the other's construction, and pydantic's `UnsupportedFieldAttributeWarning` for FastAPI's own `alias='body'`
escapes; under `-W error` it fails the build. Route construction holds one process-wide lock; requests never take it.
"""

from threading import RLock
from typing import Any

from fastapi import FastAPI
from fastapi.routing import APIRoute

SCHEMA_LOCK = RLock()


class SerializedRoute(APIRoute):
    """An `APIRoute` whose construction (dependant and schema generation) holds `SCHEMA_LOCK`."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - forwarded APIRoute arguments
        with SCHEMA_LOCK:
            super().__init__(*args, **kwargs)


def serialize_routes(app: FastAPI) -> FastAPI:
    """Make every route `app` builds from now on a `SerializedRoute`."""
    app.router.route_class = SerializedRoute
    return app
