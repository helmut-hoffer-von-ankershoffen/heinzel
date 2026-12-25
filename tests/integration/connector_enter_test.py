"""What a person types for a connector, over HTTP as the page sends it: it is in no answer and no log."""

import logging

import pytest
from fastapi.testclient import TestClient

from heinzel import Grant, Module, SignInField, SignInOutcome, SignInStatus
from heinzel.testing.transports import RestHarness

pytestmark = pytest.mark.integration

SECRET = "fixture-app-password"  # made up and low-entropy, never a real one
HEADERS = {"Authorization": "Bearer fixture-session"}
PATHS = ["/system/connector/enter", "/stream/system/connector/enter"]
ANSWERS: list[object] = []


class Notes:
    def read(self, ref: str):
        raise NotImplementedError


class Typed:
    def status(self, *, live: bool) -> SignInStatus:
        return SignInStatus(signed_in=False, live=live)

    def fields(self) -> list[SignInField]:
        return [SignInField(id="app-password", title="App password", secret=True)]

    def sign_in(self, grants, progress, stop) -> SignInOutcome:
        raise NotImplementedError

    def sign_out(self) -> str:
        return ""

    def sign_in_with(self, values) -> SignInOutcome:
        answer = ANSWERS[-1]
        if isinstance(answer, type):
            msg = f"the server refused {values['app-password'].get_secret_value()}"
            raise answer(msg)
        assert isinstance(answer, SignInOutcome)
        return answer


@pytest.fixture
def web(make_kernel):
    module = Module("notes", "Reads Notes for tests.")
    module.provides("documents", modes={"read"}, hosts=["notes.invalid"])(Notes)
    module.sign_in(grants=[Grant(id="notes-read", title="Read", explanation="Lets hz read notes.")])(Typed)
    kernel = make_kernel(builtins=True, notes=module)
    app = RestHarness(kernel, head="web", token="fixture-session").app
    return TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize(
    "answer",
    [
        SignInOutcome(state="succeeded", message="Signed in."),
        SignInOutcome(state="failed", message="No."),
        ValueError,
        KeyError,
        SystemExit,
    ],
    ids=["ok", "refused", "value", "key", "exit"],
)
def test_what_was_typed_is_in_no_answer_log_or_file(web, caplog, tmp_path, path, answer):
    ANSWERS[:] = [answer]
    with caplog.at_level(logging.DEBUG):
        said = web.post(path, headers=HEADERS, json={"name": "notes", "values": {"app-password": SECRET}})
        seen = web.get("/system/connector/access", headers=HEADERS, params={"name": "notes"})
    assert SECRET not in said.text + seen.text
    assert SECRET not in "\n".join(f"{r.getMessage()} {r.__dict__} {r.exc_text}" for r in caplog.records)
    for file in tmp_path.rglob("*"):
        assert not file.is_file() or SECRET.encode() not in file.read_bytes()


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize(
    "body",
    [
        {"name": "notes", "values": {"app-password": SECRET * 2000}},
        {"name": "notes", "values": {"app-password": [SECRET]}},
        {"name": "notes", "values": SECRET},
        {"name": "notes", "values": {"app-password": SECRET}, "password": SECRET},
        {"name": "notes", "values": {str(n): SECRET for n in range(20)}},
    ],
    ids=["too-long", "list", "text", "extra-field", "too-many"],
)
def test_a_refused_body_never_echoes_it(web, caplog, path, body):
    with caplog.at_level(logging.DEBUG):
        refused = web.post(path, headers=HEADERS, json=body)
    assert refused.status_code == 422
    assert SECRET not in refused.text
    assert SECRET not in "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)


@pytest.mark.parametrize("path", PATHS)
def test_only_the_paired_page_may_call_it(web, path):
    body = {"name": "notes", "values": {"app-password": SECRET}}
    assert web.post(path, json=body).status_code == 401
    other = {**HEADERS, "Origin": "http://evil.example"}
    assert web.post(path, headers=other, json=body).status_code == 403
    assert web.post(path, headers=HEADERS, params={"name": "notes", "values": SECRET}).status_code == 422


def test_no_agent_and_no_open_head_has_it(make_kernel):
    from heinzel.heads._exposure import exposed

    kernel = make_kernel(builtins=True)
    for head in ("mcp", "mcp-stdio", "mcp-http", "api", "cli"):
        assert "system_connector_enter" not in {item.name for item in exposed(kernel, head)}
    for head in ("mcp", "mcp-stdio", "mcp-http", "api"):
        assert not {item.name for item in exposed(kernel, head)} & {
            "system_connector_connect",
            "system_connector_disconnect",
            "system_connector_rename",
            "system_connector_access",
        }
