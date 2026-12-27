"""A link in another workspace opens the page of a Heinzel here, and nothing else another site asks for."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from heinzel.heads import web
from heinzel.heads.web._auto_update import Activity
from heinzel.heads.web._factory import middleware
from heinzel.heads.web._from_elsewhere import CSP
from heinzel.kernel import LocalWebRuntime

pytestmark = pytest.mark.unit
PAGE = "/heinzel/hz-01JZ0000000000000000000001"
CLICK = {"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    middleware(app, 8000, LocalWebRuntime(port=8000), Activity(), web.secure)

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    def anything(path: str) -> str:
        return "the app"

    return TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.mark.parametrize("site", ["same-site", "cross-site"])
def test_a_click_gets_a_page_that_leads_on_and_never_the_app(client, site):
    """The app would act on what stands behind the `#`, which a browser keeps through a redirect by a server."""
    answer = client.get(PAGE, headers=CLICK | {"Sec-Fetch-Site": site}, follow_redirects=False)
    assert answer.status_code == 200
    assert answer.headers["content-security-policy"] == CSP
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["x-frame-options"] == "DENY"
    assert f'content="0;url={PAGE}"' in answer.text
    assert f'href="{PAGE}"' in answer.text
    assert "<script" not in answer.text
    assert "the app" not in answer.text


@pytest.mark.parametrize("site", ["same-origin", "none"])
def test_a_click_here_and_an_address_typed_get_the_app(client, site):
    assert client.get(PAGE, headers=CLICK | {"Sec-Fetch-Site": site}).json() == "the app"


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Mode": "cors"},
        {"Sec-Fetch-Mode": "no-cors"},
        {"Sec-Fetch-Dest": "iframe"},
        {"Sec-Fetch-Dest": "script"},
        {"Sec-Fetch-Dest": ""},
        {"Origin": "https://elsewhere.example.test"},
        {"Origin": "http://127.0.0.1:8000"},
        {"Host": "elsewhere.example.test:8000"},
        {"Sec-Fetch-Site": "something-new"},
    ],
)
def test_nothing_but_a_click_does(client, headers):
    assert client.get(PAGE, headers=CLICK | headers).status_code == 403


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/heinzel",
        "/settings/workspaces",
        f"/api{PAGE}",
        f"{PAGE}/",
        f"{PAGE}/files",
        f"{PAGE}?say=hello",
        f"{PAGE}%0a",
        "/heinzel/hz-../../api/heinzel/crew",
        "/api/heinzel/crew",
    ],
)
def test_no_other_address_opens(client, path):
    assert client.get(path, headers=CLICK).status_code == 403


def test_nothing_is_sent_that_way(client):
    assert client.post(PAGE, headers=CLICK).status_code == 403
