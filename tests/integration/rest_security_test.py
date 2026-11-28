"""The REST head answers only local, same-origin requests and exposes nothing that spends or acts unattended."""

import re

import pytest
from fastapi.testclient import TestClient

from heinzel import Exposure, Module
from heinzel.heads import _kit, api

pytestmark = pytest.mark.integration


def notes() -> Module:
    module = Module("notes", "Test-only operations.")

    @module.operation(exposure=Exposure.READ_ONLY)
    def title() -> str:
        """Show a title."""
        return "Weekly"

    @module.operation(read_only=False)
    def touch() -> str:
        """Change something."""
        return "touched"

    return module


@pytest.fixture
def app(make_kernel):
    return api.build(make_kernel(builtins=True, notes=notes()), port=8000, allowed_hosts=["hz.example.test"])


@pytest.mark.parametrize("base", ["http://localhost:8000", "http://127.0.0.1:8000", "http://[::1]:8000"])
def test_local_requests_work(app, base):
    client = TestClient(app, base_url=base)
    assert client.get("/notes/title").json() == "Weekly"
    assert client.get("/notes/title", headers={"Origin": base}).json() == "Weekly"


def test_an_unauthenticated_write_is_refused_and_never_runs(make_kernel):
    ran = []
    module = Module("notes", "Test-only operations.")

    @module.operation(read_only=False)
    def touch() -> str:
        """Change something."""
        ran.append(True)
        return "touched"

    client = TestClient(
        api.build(make_kernel(builtins=True, notes=module), port=8000), base_url="http://localhost:8000"
    )
    response = client.post("/notes/touch")
    assert response.status_code == 403
    assert "--private" in response.json()["error"]
    assert ran == []


def test_a_read_that_does_not_declare_its_exposure_is_closed_without_a_credential(make_kernel):
    """The closed default (bfd7): `read_only=True` is every operation's default, so it never opens one by itself."""
    ran = []
    module = Module("notes", "Test-only operations.")

    @module.operation
    def peek() -> str:
        """Read something."""
        ran.append(True)
        return "peeked"

    client = TestClient(
        api.build(make_kernel(builtins=True, notes=module), port=8000), base_url="http://localhost:8000"
    )
    response = client.get("/notes/peek")
    assert response.status_code == 403
    assert "--private" in response.json()["error"]
    assert ran == []
    assert "/notes/peek" not in client.get("/openapi.json").json()["paths"]


def test_the_rest_head_reads_the_exposure_rule_at_the_published_path_at_call_time(monkeypatch, make_kernel):
    from heinzel.kernel import _exposure

    module = Module("notes", "Test-only operations.")

    @module.operation
    def peek() -> str:
        """Read something."""
        return "peeked"

    monkeypatch.setattr(_exposure, "without_login", lambda operation: Exposure.READ_ONLY)
    client = TestClient(api.build(make_kernel(notes=module)), base_url="http://localhost")
    assert client.get("/notes/peek").json() == "peeked"


def test_the_audited_reads_the_public_head_runs(make_kernel):
    """Exactly the built-in operations declared `Exposure.READ_ONLY` run without a credential (shrink-only)."""
    from pathlib import Path

    from heinzel.heads._exposure import exposed
    from heinzel.kernel._exposure import without_login

    items = exposed(make_kernel(builtins=True), "api")
    opened = sorted(item.name for item in items if without_login(item.operation) is Exposure.READ_ONLY)
    audit = Path(__file__).parents[1] / "fixtures" / "public-api-reads.txt"
    listed = [line for line in audit.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
    assert opened == listed, "an operation opened to callers without a login: review it, then list it"
    client = TestClient(api.build(make_kernel(builtins=True)), base_url="http://localhost")
    paths = {route.path: route for route in client.app.routes}  # type: ignore[attr-defined]
    for item in items:
        refused = paths["/" + "/".join(item.path)].endpoint.__name__ == f"{item.name}_refused"
        assert refused is (item.name not in listed), item.name


def test_a_public_read_still_answers_and_writes_stay_out_of_the_schema(app):
    client = TestClient(app, base_url="http://localhost:8000")
    assert client.get("/notes/title").json() == "Weekly"
    assert "/notes/title" in client.get("/openapi.json").json()["paths"]
    assert "/notes/touch" not in client.get("/openapi.json").json()["paths"]


def test_with_a_private_credential_a_write_runs(make_kernel, tmp_path):
    from datetime import UTC, datetime

    from heinzel import CurrentUser

    now = datetime(2026, 11, 28, tzinfo=UTC)
    kernel = make_kernel(builtins=True, notes=notes())
    kernel.bind(CurrentUser, CurrentUser(tmp_path / "state" / "identity"))
    credential = api.ApiBearer.issue(kernel.resolve(CurrentUser).owner(), "notes-test", now=now)
    app = api.build(kernel, port=8000, credentials=credential, audience="notes-test", clock=lambda: now)
    client = TestClient(app, base_url="http://localhost:8000")
    assert client.post("/notes/touch").status_code == 401
    headers = {"Authorization": f"Bearer {credential.secret}"}
    assert client.post("/notes/touch", headers=headers).json() == "touched"


def test_the_audited_writes_the_public_head_refuses(make_kernel):
    """Every non-private write of the built-in modules, refused without a credential (bfd7 audit, shrink-only)."""
    from pathlib import Path

    from heinzel.heads._exposure import exposed

    writes = sorted(item.name for item in exposed(make_kernel(builtins=True), "api") if not item.operation.read_only)
    audit = Path(__file__).parents[1] / "fixtures" / "public-api-writes.txt"
    listed = [line for line in audit.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
    assert writes == listed, "a new non-private write: give it a private head or heads that leave out api"
    client = TestClient(api.build(make_kernel(builtins=True)), base_url="http://localhost")
    paths = {route.path: route for route in client.app.routes}  # type: ignore[attr-defined]
    for item in exposed(make_kernel(builtins=True), "api"):
        if not item.operation.read_only:
            assert paths["/" + "/".join(item.path)].endpoint.__name__ == f"{item.name}_refused"


def test_a_configured_host_works(app):
    assert TestClient(app, base_url="http://hz.example.test:8000").get("/notes/title").status_code == 200


@pytest.mark.parametrize(
    "base",
    ["http://evil.example.test:8000", "http://localhost:9999", "http://localhost", "http://testserver"],
)
def test_a_request_naming_another_host_or_port_is_refused(app, base):
    response = TestClient(app, base_url=base).get("/notes/title")
    assert response.status_code == 403
    assert "this server answers requests to" in response.json()["error"]
    assert "api_allowed_hosts" in response.json()["error"]


def test_a_dns_rebinding_host_header_is_refused(app):
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    response = client.post("/notes/touch", headers={"Host": "attacker.example.test:8000"})
    assert response.status_code == 403


def test_a_cross_origin_request_is_refused(app):
    client = TestClient(app, base_url="http://localhost:8000")
    response = client.get("/notes/title", headers={"Origin": "https://evil.example.test"})
    assert response.status_code == 403
    assert "another origin" in response.json()["error"]


@pytest.mark.parametrize(
    ("site", "status"), [("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200)]
)
def test_without_an_origin_a_request_another_site_made_is_refused(app, site, status):
    client = TestClient(app, base_url="http://localhost:8000")
    response = client.get("/notes/title", headers={"Sec-Fetch-Site": site})
    assert response.status_code == status
    if status == 403:
        assert "Sec-Fetch-Site" in response.json()["error"]


@pytest.mark.parametrize("port", [80, 443])
def test_on_a_default_port_a_host_without_a_port_works(make_kernel, port):
    app = api.build(make_kernel(builtins=True, notes=notes()), port=port)
    assert TestClient(app, base_url="http://localhost").get("/notes/title").status_code == 200
    assert TestClient(app, base_url=f"http://localhost:{port}").get("/notes/title").status_code == 200
    assert TestClient(app, base_url="http://localhost:8000").get("/notes/title").status_code == 403


def test_spending_and_unattended_operations_are_not_rest_endpoints(make_kernel):
    client = TestClient(api.build(make_kernel(builtins=True)), base_url="http://localhost")
    assert client.post("/system/daemon/tick").status_code == 404
    assert client.post("/heinzel/wake", params={"name": "x"}).status_code == 404
    assert client.post("/workflow/run", params={"name": "x"}).status_code == 404
    assert client.get("/heinzel/list").status_code == 404  # the module's HTTP API is the web app's (ADR 0051)
    assert client.get("/system/info").status_code == 403  # an endpoint, closed without a credential (ADR 0176)


def test_the_split_of_host_headers():
    assert _kit._split("LocalHost:8000") == ("localhost", "8000")
    assert _kit._split("[::1]:8000") == ("[::1]", "8000")
    assert _kit._split("[::1]") == ("[::1]", "")
    assert _kit._split("[::1") == ("[::1", "")


def test_serve_passes_its_port(monkeypatch, make_kernel):
    import uvicorn

    served = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port: served.update(app=app, host=host, port=port))
    api.serve("127.0.0.1", 8123)
    assert TestClient(served["app"], base_url="http://localhost:8123").get("/openapi.json").status_code == 200
    assert TestClient(served["app"], base_url="http://localhost:8000").get("/system/doctor").status_code == 403
    assert (served["host"], served["port"]) == ("127.0.0.1", 8123)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.20", "::", "hz.example.test"])  # noqa: S104 - never bound
def test_without_a_credential_a_non_loopback_bind_refuses_to_start(monkeypatch, make_kernel, host):
    import uvicorn

    from heinzel import HeinzelError

    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("must not listen"))
    with pytest.raises(HeinzelError, match="--private"):
        api.serve(host, 8123)


def test_without_a_credential_allowed_host_names_refuse_to_start(monkeypatch, make_kernel):
    import uvicorn

    from heinzel import HeinzelError

    monkeypatch.setenv("HZ_API_ALLOWED_HOSTS", "hz.example.test, other.example.test")
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("must not listen"))
    with pytest.raises(HeinzelError, match=re.escape("api_allowed_hosts names hz.example.test, other.example.test")):
        api.serve("127.0.0.1", 8123)


def test_a_private_server_may_listen_beyond_loopback(monkeypatch, make_kernel, tmp_path):
    import uvicorn

    monkeypatch.setenv("HZ_API_ALLOWED_HOSTS", "other.example.test")
    served = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port: served.update(app=app, host=host, port=port))
    api.serve("0.0.0.0", 8123, private=True, credential_file=tmp_path / "api" / "c.json")  # noqa: S104 - never bound
    assert served["host"] == "0.0.0.0"  # noqa: S104 - what was passed
    assert TestClient(served["app"], base_url="http://other.example.test:8123").get("/system/info").status_code == 401


def test_the_cli_names_why_an_exposed_public_server_does_not_start(monkeypatch, make_kernel):
    import uvicorn

    from heinzel.testing.transports import CliHarness

    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("must not listen"))
    result = CliHarness(make_kernel(builtins=True)).invoke(["system", "serve", "api", "--host", "0.0.0.0"])  # noqa: S104
    assert result.exit_code == 1
    assert "Can't serve" in result.output
    assert "--private" in result.output
