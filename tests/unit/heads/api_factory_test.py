"""REST factory extraction retains public hooks for both REST and web mounts."""

import pytest

from heinzel.heads import api
from heinzel.heads.api import _auth
from heinzel.testing.transports import RestHarness

pytestmark = pytest.mark.unit


def test_factory_and_auth_historical_names_are_same_objects():
    assert api._bind_auth is _auth.bind_auth
    assert api._authorized is _auth._authorized
    assert api._validate_auth is _auth.validate_auth


@pytest.mark.parametrize(("head", "token"), [("api", None), ("web", "session-token")])
def test_mount_keeps_live_refusal_patchpoint(make_kernel, monkeypatch, head, token):
    harness = RestHarness(make_kernel(), head=head, token=token)
    with harness.client() as client:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        assert client.get("/openapi.json", headers=headers).status_code == 200
        monkeypatch.setattr(api, "request_refusal", lambda *args, **kwargs: "fixture refusal")
        response = client.get("/openapi.json", headers=headers)
        assert response.status_code == 403
        assert response.json() == {"error": "fixture refusal"}


def test_web_mount_checks_device_authority_on_each_request(make_kernel):
    devices = {"device-token": "device-id"}
    harness = RestHarness(make_kernel(), head="web", token="session-token", accept=devices.get)
    with harness.authenticated_client("device-token") as client:
        assert client.get("/openapi.json").headers["cache-control"] == "no-store"
        devices.clear()
        response = client.get("/openapi.json")
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("allowed", [False, True])
def test_live_facade_authorization_controls_constructed_app(make_kernel, monkeypatch, allowed):
    harness = RestHarness(make_kernel(), head="web", token="session-token")

    def authorize(request, header, bearer, accept):
        request.state.auth = "session"
        return allowed

    monkeypatch.setattr(api, "_authorized", authorize)
    with harness.client() as client:
        response = client.get("/openapi.json", headers={"Authorization": "Bearer session-token"})
        assert response.status_code == (200 if allowed else 401)


def test_facade_selection_and_binding_control_factory(make_kernel, monkeypatch):
    kernel = make_kernel()
    bound = []
    selected = []
    monkeypatch.setattr(api, "bind_served_tools", bound.append)

    def expose(actual, head):
        selected.append((actual, head))
        return []

    monkeypatch.setattr(api, "exposed", expose)
    harness = RestHarness(kernel)
    assert bound == [kernel]
    assert selected == [(kernel, "api")]
    assert harness.app.openapi()["paths"] == {}


def test_facade_error_and_validation_handlers(make_kernel, monkeypatch):
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse

    async def invalid(request, exc):
        return JSONResponse({"validation": "patched"}, status_code=422)

    monkeypatch.setattr(api, "_invalid_request", invalid)
    harness = RestHarness(make_kernel())

    @harness.app.get("/fixture-error")
    def fail():
        message = "fixture"
        raise api.HeinzelError(message)

    @harness.app.get("/fixture-invalid")
    def invalid_route():
        raise RequestValidationError([])

    monkeypatch.setattr(api, "_error_response", lambda exc, **kwargs: JSONResponse({"patched": True}))
    with harness.client() as client:
        assert client.get("/fixture-error").json() == {"patched": True}
        assert client.get("/fixture-invalid").json() == {"validation": "patched"}


def test_historical_api_exports_and_runtime_annotations():
    """Consumers can import the names exposed by the published API facade."""
    from typing import get_type_hints

    required = [
        "APIRoute",
        "API_HOST_HELP",
        "API_PRIVATE",
        "Annotated",
        "Any",
        "ApiBearer",
        "Awaitable",
        "Body",
        "CallIdentity",
        "Callable",
        "ConfigDict",
        "Coroutine",
        "CurrentUser",
        "DEFAULT_PORTS",
        "Depends",
        "Exposed",
        "FORBIDDEN",
        "FastAPI",
        "FieldInfo",
        "HEAD",
        "HTTPBearer",
        "HTTPException",
        "HeinzelError",
        "Iterable",
        "JSONResponse",
        "Kernel",
        "LOCAL_PERMISSIONS",
        "LOOPBACK",
        "Literal",
        "Message",
        "NotSupportedError",
        "Path",
        "Query",
        "Request",
        "RequestValidationError",
        "Response",
        "SubscriptionUsageLimitError",
        "UNAUTHORIZED",
        "UNAVAILABLE",
        "UTC",
        "WEB_HOST_HELP",
        "bind_served_tools",
        "boot",
        "bounded_body_route",
        "build",
        "calling",
        "create_model",
        "datetime",
        "endpoint",
        "error_body",
        "exposed",
        "get_args",
        "get_origin",
        "hmac",
        "inspect",
        "mark_authenticated_presence",
        "normal_body",
        "parameters",
        "refusal",
        "request_person",
        "request_refusal",
        "serve",
        "stream_endpoint",
        "streamed",
    ]
    assert set(required) <= vars(api).keys()
    assert get_type_hints(api.serve)["port"] is int
