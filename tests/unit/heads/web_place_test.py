"""A device says where it is for its person; only the app on this Mac says where the workspace is (ADR 0251)."""

import json
import logging

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from heinzel.heads.web._place import (
    CLOCK,
    DEVICE,
    MAX_BODY,
    MINE,
    PROOF,
    TOUCHED,
    WORKSPACE,
    add_place,
    forget_unpaired,
    proof_of,
)
from heinzel.spec._place import Places, device_key, who_asks, with_the_message

pytestmark = pytest.mark.unit

OWN = "a1b2c3d4e5f6a7b8"
LISBON = {"latitude": 38.72231, "longitude": -9.13934, "accuracy": 900, "at": "2026-12-28T12:00:00Z"}
GIVEN = {"word": "given", "place": LISBON}
HERE = {"host": "127.0.0.1:8737"}
PHONE = {DEVICE: OWN, CLOCK: "Europe/Lisbon", "x-heinzel-screen": "phone-browser"}
SECRET = "made-by-the-app"


class Kept(Places):
    def __init__(self, *, fails: bool = False, wanted: bool = True) -> None:
        self.said, self.fails, self.wanted = [], fails, wanted

    def _keep(self, *said: object) -> None:
        if self.fails:
            raise OSError(LISBON["latitude"])
        self.said.append(said)

    def heard(self, asker, credential, *, touched) -> None:
        self._keep("heard", asker, credential, touched)

    def tell(self, asker, credential, word, fix, **more: bool) -> bool:
        self._keep("mine", asker, credential, word, fix, *(name for name, said in more.items() if said))
        return self.wanted

    def wants_workspace(self) -> bool:
        return self.wanted

    def tell_workspace(self, fix) -> bool:
        self._keep("workspace", fix, who_asks().device)
        return self.wanted

    def unpaired(self, credential) -> None:
        self._keep("unpaired", credential)


class Desk:
    def __init__(self, service: Places | None) -> None:
        self.service = service

    def provides(self, kind: type) -> bool:
        return kind is Places and self.service is not None

    def resolve(self, _kind: type) -> Places | None:
        return self.service


def client(service: Places | None, auth: str = "session") -> TestClient:
    app = FastAPI()

    @app.middleware("http")
    async def signed_in(request: Request, call_next):
        request.state.auth = auth
        if auth == "device":
            request.state.device = "d1"
        return await call_next(request)

    @app.post("/say")
    async def say() -> dict:
        asker = who_asks()
        return {"asker": asker and [asker.device, asker.screen, asker.zone], "message": with_the_message()}

    add_place(app, Desk(service), lambda: SECRET)
    return TestClient(app)


def app_says(kept: Places | None, said: dict, auth: str = "session", **headers: str):
    body = json.dumps(said).encode()
    return client(kept, auth).post(WORKSPACE, content=body, headers={**HERE, PROOF: proof_of(SECRET, body), **headers})


def test_a_device_is_known_by_its_credential_and_its_own_id_never_by_the_body() -> None:
    kept = Kept()
    answer = client(kept, "device").post(MINE, json={**GIVEN, "device": "somebody-else", "new": 1}, headers=PHONE)
    assert (answer.status_code, answer.json()) == (200, {"know": True})
    assert answer.headers["cache-control"] == "no-store"
    [(_, asker, credential, word, fix)] = kept.said
    assert asker.device == device_key("device:d1", OWN)
    assert (asker.screen, asker.zone, credential, word) == ("phone-browser", "Europe/Lisbon", "device:d1", "given")
    assert (fix.latitude, fix.longitude) == (38.72, -9.14)


def test_who_presses_for_it_uses_that_device_from_then_on() -> None:
    kept = Kept()
    assert client(kept).post(MINE, json=GIVEN, headers={**PHONE, TOUCHED: "1"}).status_code == 200
    assert [each[0] for each in kept.said] == ["mine", "heard"]
    assert kept.said[1][3] is True


def test_every_request_knows_its_device_and_its_message_keeps_only_the_minutes() -> None:
    kept = Kept()
    said = client(kept).post("/say", headers={**PHONE, CLOCK: "Asia/Kolkata", TOUCHED: "1"}).json()
    key = device_key("session", OWN)
    assert said == {"asker": [key, "phone-browser", "Asia/Kolkata"], "message": {"device": key, "minutes": 330}}
    assert kept.said[0][0::3] == ("heard", True)
    assert client(kept).post("/say").json() == {"asker": ["", "", ""], "message": {}}
    assert len(kept.said) == 1
    assert client(Kept(fails=True)).post("/say", headers=PHONE).status_code == 200


@pytest.mark.parametrize(
    ("screen", "zone", "taken"),
    [("browser", "UTC", ""), ("browser", "Mars/Base", ""), ("browser", "Europe/Lisbon", "Europe/Lisbon")],
)
def test_a_browser_that_says_utc_hides_its_zone(screen: str, zone: str, taken: str) -> None:
    headers = {**PHONE, "x-heinzel-screen": screen, CLOCK: zone}
    said = client(Kept()).post("/say", headers=headers).json()
    assert said["asker"][2] == taken
    assert ("minutes" in said["message"]) is bool(taken)


@pytest.mark.parametrize("headers", [{}, {DEVICE: "short"}, {DEVICE: "x" * 65}])
def test_without_a_device_there_is_no_place(headers: dict[str, str]) -> None:
    kept = Kept()
    assert client(kept).post(MINE, json=GIVEN, headers=headers).status_code == 422
    assert kept.said == []


def test_a_request_nobody_signed_in_for_says_nothing() -> None:
    kept = Kept()
    assert client(kept, "picture").post(MINE, json=GIVEN, headers=PHONE).status_code == 422
    assert kept.said == []


def test_the_app_on_this_mac_says_where_the_workspace_is_and_takes_it_back() -> None:
    kept = Kept()
    assert app_says(kept, GIVEN).json() == {"know": True}
    assert app_says(kept, {"word": "off"}).status_code == 200
    assert app_says(kept, {"word": "unknown"}).status_code == 200  # it couldn't measure: what was known stays
    assert [each[1] and each[1].latitude for each in kept.said] == [38.72, None]


def test_the_app_names_itself_as_its_page_does_and_hears_that_its_place_is_not_wanted() -> None:
    kept = Kept(wanted=False)
    assert app_says(kept, {"word": "unknown"}, **PHONE).json() == {"know": False}
    assert app_says(kept, GIVEN, **PHONE).json() == {"know": False}
    client(kept).post(MINE, json={**GIVEN, "pressed": True}, headers=PHONE)
    [(_, _, app), mine] = kept.said
    assert app == mine[1].device == device_key("session", OWN)
    assert mine[-1] == "pressed"


@pytest.mark.parametrize(
    ("auth", "headers"),
    [
        ("session", {PROOF: ""}),  # a browser on this Mac, or an SSH tunnel to it
        ("session", {PROOF: proof_of("another", b"{}")}),
        ("device", {}),
        ("picture", {}),
        ("session", {"host": "larch.birch.ts.net"}),
        ("session", {"host": "192.168.1.7:8737"}),
        ("session", {"x-forwarded-for": "192.168.1.8"}),
    ],
)
def test_nobody_else_says_where_the_workspace_is(auth: str, headers: dict[str, str]) -> None:
    kept = Kept()
    assert app_says(kept, GIVEN, auth, **headers).status_code == 403
    assert kept.said == []


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"{",
        b'{"word": "given"}',
        b'{"word": "denied", "place": {"latitude": 38.72, "longitude": -9.14, "at": "2026-12-28T12:00:00Z"}}',
        b'{"word": "maybe"}',
        b'{"word": "given", "place": {"latitude": 938.72, "longitude": -9.14, "at": "2026-12-28T12:00:00Z"}}',
        b" " * (MAX_BODY + 1),
    ],
)
def test_what_is_no_place_is_refused_and_never_repeated(body: bytes) -> None:
    kept = Kept()
    answer = client(kept).post(MINE, content=body, headers=PHONE)
    assert answer.status_code == 422
    assert "38.7" not in answer.text
    assert kept.said == []


def test_an_hz_without_the_module_has_no_such_route() -> None:
    assert client(None).post(MINE, json=GIVEN, headers=PHONE).status_code == 404
    assert app_says(None, GIVEN).status_code == 404


def test_an_ended_pairing_is_forgotten_and_the_log_names_no_place(caplog) -> None:
    kept = Kept()
    forget_unpaired(Desk(kept), "d1")
    assert kept.said == [("unpaired", "device:d1")]
    with caplog.at_level(logging.DEBUG):
        forget_unpaired(Desk(Kept(fails=True)), "d1")
        client(Kept(fails=True)).post("/say", headers=PHONE)
    assert "web.place.unforgotten" in caplog.text
    assert "38.7" not in caplog.text + "".join(str(vars(each)) for each in caplog.records)
