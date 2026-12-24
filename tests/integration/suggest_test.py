"""Suggest a change through the heads (ADR 0141): the app and a terminal file the same issue in the tracker that is
bound, in the owner's name; without the preview, a tracker or a person nothing is filed."""

import base64
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from heinzel import Config, HeinzelError, Issue, JobInactive, Kernel, Module, NothingDue
from heinzel.heads._exposure import exposed
from heinzel.kernel import CurrentUser
from heinzel.modules.suggest import BODY_LIMIT, FEATURE, progress
from heinzel.modules.system.capability._service import CapabilityService
from heinzel.testing.heads import operate
from heinzel.testing.transports import WebHarness
from tests.integration.tracker_test import AcmeTracker, acme

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
PNG = b"\x89PNG\r\n\x1a\n" + b"made up"
WISH = {"text": "Show the seconds. I count them.", "page": "Today", "element": "Clock", "theme": "dark"}


@pytest.fixture
def booted(make_kernel, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Kernel]:
    AcmeTracker.reset()
    AcmeTracker.clock[0] = datetime.now(UTC)  # its made-up clock starts in the past, where no look asks
    monkeypatch.setenv("HZ_FEATURES", FEATURE)

    def boot(tracker: Module | None = None, **data: object) -> Kernel:
        bound = {"capabilities": {"tracker": "acme"}} if tracker else {}
        extra = {"acme": tracker} if tracker else {}
        return make_kernel(builtins=True, config=Config(files=(), data={**bound, **data}), **extra)

    return boot


def client(kernel: Kernel) -> TestClient:
    return WebHarness(kernel, token=TOKEN, port=8000).client()


def job(kernel: Kernel) -> object:
    return kernel.call(progress)


def states(web: TestClient) -> list[tuple[str, str, bool]]:
    shown = web.get("/api/suggest/list", headers=AUTH).json()["suggestions"]
    return [(each["key"], each["state"], each["done"]) for each in shown]


def notices(web: TestClient) -> list[dict[str, str]]:
    return web.get("/api/system/notify/list", headers=AUTH).json()["notices"]


def test_the_app_files_a_wish_with_its_place_and_picture_in_the_owners_name(booted):
    kernel = booted(acme(), suggest={"project": "ACME"})
    web = client(kernel)
    assert web.get("/api/suggest/ready", headers=AUTH).json() == {
        "ready": True,
        "reason": None,
        "tracker": "ACME",
        "project": "ACME",
    }

    answer = web.post("/api/suggest/send", headers=AUTH, json={**WISH, "picture": base64.b64encode(PNG).decode()})

    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "key": "ACME-1",
        "title": "Show the seconds",
        "url": "https://acme.invalid/ACME-1",
        "picture": "attached",
        "problem": None,
        "followed": True,
    }
    owner = kernel.resolve(CurrentUser).owner().id
    issue = AcmeTracker.issues["ACME-1"]
    assert (issue.reporter, issue.labels) == (owner, ["from-hz", "wish"])
    assert AcmeTracker.files == {"issues/ACME-1/picture.png": PNG}
    assert {actor for _, actor, _ in AcmeTracker.events} == {owner}
    created = AcmeTracker.events[0][2]
    assert created.startswith("create: Show the seconds. I count them.\n\n- Page: Today\n- Element: Clock\n")
    assert created.endswith("- Look: dark type=feature")


def test_a_terminal_files_a_bug_with_a_picture_from_a_file(booted, tmp_path: Path):
    (tmp_path / "shot.png").write_bytes(PNG)
    result = operate(
        "cli", booted(acme()), "suggest.send", text="It hangs.", kind="bug", picture=str(tmp_path / "shot.png")
    )
    assert result.status == 0, result.detail
    assert AcmeTracker.issues["heinzel-1"].labels == ["from-hz", "bug"]
    assert list(AcmeTracker.files.values()) == [PNG]


def test_the_app_never_reads_a_file_of_this_computer_for_a_caller(booted, tmp_path: Path):
    (tmp_path / "shot.png").write_bytes(PNG)
    answer = client(booted(acme())).post(
        "/api/suggest/send", headers=AUTH, json={**WISH, "picture": str(tmp_path / "shot.png")}
    )
    assert answer.status_code == 400
    assert "base64" in answer.json()["error"]
    assert AcmeTracker.issues == {}


def test_without_the_preview_nothing_is_offered_and_nothing_is_filed(booted, monkeypatch):
    monkeypatch.setenv("HZ_FEATURES", "")
    web = client(booted(acme()))
    ready = web.get("/api/suggest/ready", headers=AUTH).json()
    assert ready["ready"] is False
    assert "switched off" in ready["reason"]
    assert web.post("/api/suggest/send", headers=AUTH, json=WISH).status_code == 400
    assert AcmeTracker.issues == {}


def read_only() -> Module:
    module = Module("acme", "A tracker that only reads.")
    module.provides("tracker", modes={"read"}, hosts=["acme.invalid"])(AcmeTracker)
    return module


@pytest.mark.parametrize("tracker", [None, read_only()], ids=["none", "read-only"])
def test_without_a_tracker_that_writes_it_is_not_offered_and_doctor_has_no_finding(booted, tracker):
    kernel = booted(tracker)
    web = client(kernel)
    assert web.get("/api/suggest/ready", headers=AUTH).json()["ready"] is False
    assert web.post("/api/suggest/send", headers=AUTH, json=WISH).status_code == 400
    assert AcmeTracker.issues == {}
    checks = operate("cli", kernel, "system.capability.list").payload
    assert [use["requester"] for use in checks["uses"] if use["requester"] == "suggest send"] == ["suggest send"]
    findings = kernel.resolve(CapabilityService).checks()
    assert not [finding for finding in findings if "suggest" in finding.detail]


def test_a_stranger_and_a_foreign_page_file_nothing(booted):
    web = client(booted(acme()))
    assert web.post("/api/suggest/send", json=WISH).status_code == 401
    assert (
        web.post("/api/suggest/send", headers={**AUTH, "Origin": "https://evil.example"}, json=WISH).status_code == 403
    )
    assert web.get("/api/suggest/ready").status_code == 401
    assert AcmeTracker.issues == {}


def test_a_request_past_the_limit_is_refused_unread(booted):
    answer = client(booted(acme())).post(
        "/api/suggest/send", headers=AUTH, json={**WISH, "picture": "A" * (BODY_LIMIT + 1)}
    )
    assert answer.status_code == 413
    assert AcmeTracker.issues == {}


def test_the_app_shows_how_each_one_stands_and_a_notice_says_once_when_it_is_done(booted):
    kernel = booted(acme())
    web = client(kernel)
    assert web.get("/api/suggest/list", headers=AUTH).json() == {"suggestions": [], "problem": None}
    assert isinstance(job(kernel), NothingDue)
    web.post("/api/suggest/send", headers=AUTH, json=WISH)
    tracker = AcmeTracker()
    tracker.transition("heinzel-1", "in_progress", "builder")
    assert states(web) == [("heinzel-1", "in_progress", False)]
    assert job(kernel) == {"told": 0}

    tracker.close("heinzel-1", "builder", "Shown now.")
    assert states(web) == [("heinzel-1", "closed", True)]
    assert notices(web) == []  # asking for the list tells nothing: the background job does
    assert job(kernel) == {"told": 1}
    [notice] = notices(web)
    assert (notice["title"], notice["body"], notice["route"]) == (
        "Done: Show the seconds",
        "You suggested this. Shown now.",
        "/?panel=suggestions",
    )
    rests = job(kernel)  # a closed one has one look a day
    assert isinstance(rests, NothingDue)
    assert rests.until is not None
    assert timedelta(hours=23) < rests.until - datetime.now(UTC) <= timedelta(days=1)

    tracker.transition("heinzel-1", "in_progress", "builder")  # opened again, long before that look
    assert isinstance(job(kernel), NothingDue)
    assert states(web) == [("heinzel-1", "in_progress", False)]  # who opens the list is not told "Done"


def test_one_closed_as_not_wanted_never_reads_done(booted):
    kernel = booted(acme())
    web = client(kernel)
    web.post("/api/suggest/send", headers=AUTH, json=WISH)
    AcmeTracker().close("heinzel-1", "builder", "Too small for a clock.")
    AcmeTracker.issues["heinzel-1"] = AcmeTracker.issues["heinzel-1"].model_copy(update={"state": "not_planned"})
    assert states(web) == [("heinzel-1", "not_planned", False)]
    assert job(kernel) == {"told": 1}
    [notice] = notices(web)
    assert (notice["title"], notice["body"]) == (
        "Not planned: Show the seconds",
        "You suggested this. Too small for a clock.",
    )
    shown = operate("cli", kernel, "suggest.list")
    assert shown.payload["suggestions"][0]["closed_at"] is not None


def test_a_tracker_that_is_away_is_named_and_is_no_failed_job(booted, monkeypatch):
    kernel = booted(acme())
    web = client(kernel)
    web.post("/api/suggest/send", headers=AUTH, json=WISH)

    def away(*_: object) -> list[Issue]:
        msg = "The tracker is away"
        raise HeinzelError(msg)

    monkeypatch.setattr(AcmeTracker, "issues_updated", away)
    assert job(kernel) == {"told": 0, "problem": "The tracker is away"}
    answer = web.get("/api/suggest/list", headers=AUTH).json()
    assert answer["problem"] == "The tracker is away"
    assert [shown["key"] for shown in answer["suggestions"]] == ["heinzel-1"]


def test_without_the_preview_or_a_tracker_the_job_asks_nobody(booted, monkeypatch):
    client(booted(acme())).post("/api/suggest/send", headers=AUTH, json=WISH)
    without = booted()
    assert job(without) == JobInactive(reason="No tracker can be asked.")
    listed = client(without).get("/api/suggest/list", headers=AUTH).json()
    assert [shown["key"] for shown in listed["suggestions"]] == ["heinzel-1"]
    assert "No tracker" in listed["problem"]
    monkeypatch.setenv("HZ_FEATURES", "")
    assert isinstance(job(booted(acme())), NothingDue)


def test_no_agent_sees_it(booted):
    assert not [item for item in exposed(booted(acme()), "mcp") if "suggest" in item.path]
