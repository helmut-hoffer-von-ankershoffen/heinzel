"""Every route of a serialized app builds under the one process-wide schema lock."""

from threading import Thread

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from pydantic import BaseModel

from heinzel.heads import _route_schema
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


class Body(BaseModel):
    name: str


async def create(body: Body) -> None:
    return None


def test_serialized_app_builds_serialized_routes() -> None:
    app = _route_schema.serialize_routes(FastAPI())
    app.router.add_api_route("/items", create, methods=["POST"])
    routes = [route for route in app.routes if isinstance(route, APIRoute)]
    assert routes
    assert all(isinstance(route, _route_schema.SerializedRoute) for route in routes)


def test_route_waits_while_another_thread_holds_the_lock() -> None:
    app = _route_schema.serialize_routes(FastAPI())
    built: list[str] = []

    def add() -> None:
        app.router.add_api_route("/items", create, methods=["POST"])
        built.append("/items")

    with _route_schema.SCHEMA_LOCK:
        worker = Thread(target=add)
        worker.start()
        worker.join(timeout=scaled(0.2))
        assert worker.is_alive()
        assert not built
    worker.join(timeout=scaled(5))
    assert built == ["/items"]
