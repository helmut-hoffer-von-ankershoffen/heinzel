"""Both doors by which an app tells of the places its person named, with their checks (ADR 0264)."""

import json
import logging
import lzma

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from heinzel.heads.web import _named_places
from heinzel.heads.web._named_places import ACTION, MAX_BODY, PATH, add_named_places
from heinzel.heads.web._place import PROOF, forget_unpaired, proof_of
from heinzel.kernel import Notifications
from heinzel.modules.system.place._towns import Towns
from heinzel.spec._errors import HeinzelError
from heinzel.spec._named_places import NamedPlaces
from tests._log_said import all_said

pytestmark = pytest.mark.unit
SECRET, HERE = "made-by-the-app", {"host": "127.0.0.1:8737"}
SAID = {"v": 1, "own": "a1b2c3d4e5f6a7b8", "screen": "mac-app", "may": "always", "fix": {"latitude": 38.72}}


class Kept(NamedPlaces):
    def __init__(self) -> None:
        self.said, self.answer = [], {"v": 1, "places": [], "circles": []}

    def told(self, credential, body):
        self.said.append((credential, body))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def unpaired(self, credential) -> None:
        self.said.append(("unpaired", credential))


class Notices(Notifications):
    def __init__(self) -> None:
        self.actions = {}

    def add_device_action(self, name, scope, run, enabled) -> None:
        self.actions[name] = (scope, run, enabled)

    def action_parent(self, device):
        return "d1" if device == "push-1" else None


class Desk:
    def __init__(self) -> None:
        self.has = {NamedPlaces: Kept(), Notifications: Notices()}

    def provides(self, kind: type) -> bool:
        return kind in self.has

    def resolve(self, kind: type):
        return self.has[kind]


@pytest.fixture
def desk() -> Desk:
    return Desk()


def post(desk: Desk, said: object = SAID, auth: str = "session", body: bytes | None = None, **headers: str):
    app = FastAPI()

    @app.middleware("http")
    async def signed_in(request: Request, call_next):
        request.state.auth = auth
        return await call_next(request)

    add_named_places(app, desk, lambda: SECRET)
    body = body if body is not None else json.dumps(said).encode()
    return TestClient(app).post(PATH, content=body, headers={**HERE, PROOF: proof_of(SECRET, body), **headers})


def test_the_mac_app_speaks_to_its_own_hz(desk) -> None:
    answer = post(desk)
    assert (answer.status_code, answer.json()) == (200, {"v": 1, "places": [], "circles": []})
    assert answer.headers["cache-control"] == "no-store"
    assert desk.has[NamedPlaces].said == [("session", json.dumps(SAID).encode())]


@pytest.mark.parametrize(
    ("auth", "headers"),
    [("session", {PROOF: ""}), ("device", {}), ("session", {"host": "larch.birch.ts.net"})],
)
def test_nobody_else_speaks_there(desk, auth: str, headers: dict[str, str]) -> None:
    assert post(desk, auth=auth, **headers).status_code == 403
    assert desk.has[NamedPlaces].said == []


def test_too_much_nonsense_a_locked_list_and_no_places(desk) -> None:
    kept = desk.has[NamedPlaces]
    assert post(desk, body=b"x" * (MAX_BODY + 1)).status_code == 413
    kept.answer = None
    assert post(desk).status_code == 422
    kept.answer = HeinzelError("busy with 38.72")
    refused = post(desk)
    assert (refused.status_code, "38.72" in refused.text) == (503, False)
    del desk.has[NamedPlaces]
    assert post(desk).status_code == 404


def test_the_signed_door_goes_by_the_pairing_never_by_the_body(desk) -> None:
    post(desk)
    scope, run, enabled = desk.has[Notifications].actions[ACTION]
    assert (scope, enabled()) == ("place", True)
    assert run("push-1", b"{}")[0] == 200
    assert desk.has[NamedPlaces].said[-1] == ("device:d1", b"{}")
    assert run("push-2", b"{}")[0] == 401
    assert len(desk.has[NamedPlaces].said) == 2


def test_switched_off_both_doors_are_not_there(desk, monkeypatch) -> None:
    monkeypatch.setattr(_named_places, "users_feature_enabled", lambda _: False)
    assert post(desk).status_code == 404
    _, run, enabled = desk.has[Notifications].actions[ACTION]
    assert (enabled(), run("push-1", b"{}")[0]) == (False, 404)


def test_nothing_of_it_is_logged_and_the_end_of_a_pairing_is_passed_on(desk, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    post(desk)
    assert "38.72" not in all_said(caplog.records)
    forget_unpaired(desk, "d1")
    assert desk.has[NamedPlaces].said[-1] == ("unpaired", "device:d1")


def test_the_real_hz_has_the_places_at_its_doors_and_a_town_out_of_its_list(make_kernel, monkeypatch, tmp_path) -> None:
    kernel = make_kernel(builtins=True)
    app = FastAPI()

    @app.middleware("http")
    async def signed_in(request: Request, call_next):
        request.state.auth = "session"
        return await call_next(request)

    add_named_places(app, kernel, lambda: SECRET)
    said = {**SAID, "fix": {"latitude": 38.7223, "longitude": -9.1393, "accuracy": 20, "at": "2026-12-28T12:00:00Z"}}
    body = json.dumps(said).encode()
    answer = TestClient(app).post(PATH, content=body, headers={**HERE, PROOF: proof_of(SECRET, body)})
    assert answer.json() == {"v": 1, "revision": 0, "watch": False, "taken": [], "places": [], "circles": []}
    assert kernel.resolve(Notifications).has_device_action(ACTION)
    places = kernel.resolve(NamedPlaces)
    monkeypatch.setattr(places, "towns", Towns(tmp_path / "none.xz"))
    with pytest.raises(HeinzelError, match="no list of towns"):
        places.set_town("parents", "Porto")
    listed = tmp_path / "towns.tsv.xz"
    listed.write_bytes(lzma.compress(b"Porto\tPorto\tPortugal\t41.15\t-8.61\t249633\t"))
    monkeypatch.setattr(places, "towns", Towns(listed))
    made = places.set_town("parents", "Porto")
    assert "Porto" in made.where
    again = TestClient(app).post(PATH, content=body, headers={**HERE, PROOF: proof_of(SECRET, body)}).json()
    assert [each["id"] for each in again["places"]] == [made.id]
    assert len(again["circles"]) == 2
