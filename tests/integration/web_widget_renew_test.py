"""The widget renews its own reading credential while no page is open: with the one it holds, and never for long."""

import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.routing import APIRoute
from pydantic import AwareDatetime, BaseModel, ConfigDict

from heinzel.heads.web._attention import FEATURE as ATTENTION
from heinzel.heads.web._widget_cards import FEATURE
from heinzel.modules.system.client._devices import RENEWED_FOR, RENEWED_FROM, RENEWED_UNOPENED, Devices, digest
from heinzel.modules.system.client._widget_fence import FenceConflictError, Request
from heinzel.modules.system.client._widget_records import WidgetNotOpenedError
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration
RENEW = "/api/_web/widget-renew"
SESSION = "fixture-session-token"
OWNER = "owner"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 9, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def credential() -> str:
    return "hzw_" + secrets.token_urlsafe(32)


def asked(fence, token: str, *, attempt: str = "", operation: str = "issue") -> Request:
    commitment = digest(token) if operation == "issue" else None
    return Request(fence.epoch, fence.revision, attempt or secrets.token_hex(16), operation, commitment)


class Store:
    """One paired device whose page gave its widget a credential, and a clock a test can turn."""

    def __init__(self, folder) -> None:
        self.clock = Clock()
        self.devices = Devices(folder, clock=self.clock)
        paired, self.token = self.devices.pair("phone")
        self.pairing = paired.id
        self.used = paired.last_used
        self.first = credential()
        self.by_page(self.first)
        self.workspace = self.devices.paired()[0].widget_fence.workspace

    def by_page(self, token: str, **more):
        fence = self.devices.widget_fence_negotiate(self.pairing, self.token, OWNER)
        return self.devices.widget_fence_mutate(self.pairing, self.token, OWNER, asked(fence, token, **more))

    def stands(self, held: str):
        return self.devices.widget_renewable(held, OWNER, self.workspace)

    def send(self, held: str, request: Request):
        return self.devices.widget_renew(held, OWNER, self.workspace, request)

    def renew(self, held: str, token: str, **more):
        return self.send(held, asked(self.stands(held)[0], token, **more))

    def reads(self, token: str) -> bool:
        return self.devices.widget_check(token, OWNER, self.workspace) == self.pairing


@pytest.fixture
def store(tmp_path) -> Store:
    return Store(tmp_path / "devices")


def test_a_renewal_gives_three_days_and_is_no_use_of_the_pairing(store):
    store.clock.now += timedelta(hours=20)
    token = credential()
    _, receipt, open_by = store.renew(store.first, token)
    assert receipt.expires == store.clock.now + RENEWED_FOR
    assert open_by == store.used + RENEWED_UNOPENED
    assert store.devices.paired()[0].last_used == store.used
    assert store.reads(token)
    store.clock.now += RENEWED_FOR
    assert not store.reads(token)
    kept = store.devices.path.read_text()
    assert token not in kept
    assert store.first not in kept


def test_the_one_before_reads_until_the_new_one_was_used(store):
    token = credential()
    store.renew(store.first, token)
    assert store.reads(store.first), "the answer may have been lost"
    assert store.reads(token)
    assert not store.reads(store.first)
    assert store.stands(store.first) is None
    assert store.reads(token)


def test_the_one_before_ends_at_its_own_end_even_unused(store):
    store.clock.now += timedelta(hours=20)
    token = credential()
    store.renew(store.first, token)
    store.clock.now += timedelta(hours=4)
    assert not store.reads(store.first)
    assert store.reads(token)


def test_the_last_renewal_ends_fourteen_days_after_the_page_was_open(store):
    held = store.first
    for day in range(1, 14):
        store.clock.now = store.used + timedelta(days=day) - timedelta(minutes=1)
        if store.devices.paired()[0].widget.expires - store.clock.now > RENEWED_FROM:
            continue
        token = credential()
        ends = store.renew(held, token)[1].expires
        assert ends == min(store.clock.now + RENEWED_FOR, store.used + RENEWED_UNOPENED)
        held = token
    store.clock.now = store.used + RENEWED_UNOPENED - timedelta(seconds=1)
    assert store.reads(held)
    store.clock.now = store.used + RENEWED_UNOPENED
    assert not store.reads(held)
    assert store.send(held, asked(store.devices.paired()[0].widget_fence, credential())) is None
    assert store.devices.check(store.token), "opening the app"
    again = credential()
    store.by_page(again)
    assert store.renew(again, credential())[1].expires == store.clock.now + RENEWED_FOR


def test_a_credential_that_outlives_the_fourteen_days_still_begins_nothing(store):
    """The page can give one for a day without being counted as open, within the hour `last_used` is rounded to."""
    store.clock.now = store.used + RENEWED_UNOPENED - timedelta(minutes=30)
    late = credential()
    store.by_page(late)
    store.clock.now = store.used + RENEWED_UNOPENED
    assert store.reads(late)
    with pytest.raises(WidgetNotOpenedError):
        store.stands(late)
    with pytest.raises(WidgetNotOpenedError):
        store.send(late, asked(store.devices.paired()[0].widget_fence, credential()))


def test_renewals_alone_never_keep_a_pairing(store):
    held = store.first
    for _ in range(62):
        store.clock.now += timedelta(hours=12)
        token = credential()
        try:
            if store.stands(held) and store.renew(held, token):
                held = token
        except (WidgetNotOpenedError, FenceConflictError):
            continue
    assert store.devices.check(store.token) is None


def test_a_lost_answer_is_asked_again_and_gives_no_second_credential(store):
    token, attempt = credential(), "a" * 32
    fence, _ = store.stands(store.first)
    request = asked(fence, token, attempt=attempt)
    first = store.send(store.first, request)
    store.clock.now += timedelta(hours=2)
    assert store.send(store.first, request) == first, "the end does not move"
    for other in (asked(fence, credential(), attempt=attempt), asked(fence, credential())):
        with pytest.raises(FenceConflictError):
            store.send(store.first, other)
    assert store.reads(token)
    assert store.send(store.first, request) is None, "the new one was used"


def test_the_one_before_begins_no_other_renewal(store):
    store.renew(store.first, credential())
    with pytest.raises(FenceConflictError):
        store.renew(store.first, credential())


def test_a_renewal_comes_only_near_the_end(store):
    token = credential()
    store.renew(store.first, token)
    with pytest.raises(FenceConflictError):
        store.renew(token, credential())
    store.clock.now += RENEWED_FOR - RENEWED_FROM
    assert store.renew(token, credential())


def test_what_the_page_took_back_ends_both(store):
    token = credential()
    store.renew(store.first, token)
    fence = store.devices.paired()[0].widget_fence
    store.by_page("", operation="revoke")
    for held in (store.first, token):
        assert not store.reads(held)
        assert store.stands(held) is None
        assert store.send(held, asked(fence, credential())) is None
        assert store.send(held, asked(store.devices.paired()[0].widget_fence, credential())) is None


def test_what_the_page_gives_anew_ends_both(store):
    token, page = credential(), credential()
    store.renew(store.first, token)
    store.by_page(page)
    assert [store.reads(each) for each in (store.first, token, page)] == [False, False, True]


def test_a_renewal_takes_nothing_back(store):
    with pytest.raises(FenceConflictError):
        store.renew(store.first, "", operation="revoke")
    assert store.reads(store.first)


def test_an_unpaired_device_gets_none_even_between_question_and_answer(store):
    fence, _ = store.stands(store.first)
    store.devices.revoke(store.pairing)
    assert store.send(store.first, asked(fence, credential())) is None
    assert store.stands(store.first) is None


def test_a_wrong_clock_of_this_computer_makes_nothing_last_longer(store):
    right = store.clock.now
    store.clock.now = right - timedelta(days=5)
    with pytest.raises(FenceConflictError):
        store.renew(store.first, credential())
    assert store.reads(store.first)
    store.clock.now = right + timedelta(hours=23)
    token = credential()
    ahead = store.renew(store.first, token)[1].expires
    store.clock.now = right
    assert store.reads(token)
    with pytest.raises(FenceConflictError):
        store.renew(token, credential())
    store.clock.now = ahead
    assert not store.reads(token)


def together(*ways) -> list[bool]:
    def ask(way) -> bool:
        try:
            return way() is not None
        except FenceConflictError:
            return False

    with ThreadPoolExecutor(len(ways)) as pool:
        return list(pool.map(ask, ways))


def test_the_page_and_the_widget_at_the_same_moment_leave_one_credential(store):
    fence, _ = store.stands(store.first)
    page, widget = credential(), credential()
    by_page, by_widget = asked(fence, page), asked(fence, widget)
    won = together(
        lambda: store.devices.widget_fence_mutate(store.pairing, store.token, OWNER, by_page),
        lambda: store.send(store.first, by_widget),
    )
    assert sorted(won) == [False, True]
    assert [store.reads(page), store.reads(widget)] == won


def test_the_app_and_the_widget_send_the_same_attempt(store):
    fence, _ = store.stands(store.first)
    token = credential()
    request = asked(fence, token)
    assert together(lambda: store.send(store.first, request), lambda: store.send(store.first, request)) == [True, True]
    assert store.reads(token)


def test_there_are_never_more_than_two(store):
    second, third = credential(), credential()
    store.renew(store.first, second)
    assert store.stands(second), "asking for the next is a use already"
    assert not store.reads(store.first)
    store.clock.now += RENEWED_FOR - RENEWED_FROM
    store.renew(second, third)
    assert store.reads(second)
    assert store.reads(third)
    assert not store.reads(second)


def test_when_the_first_use_cannot_be_written_it_is_no_use(store, monkeypatch):
    token = credential()
    store.renew(store.first, token)

    def full(*_: object) -> None:
        msg = "full"
        raise OSError(msg)

    with monkeypatch.context() as broken:
        broken.setattr(store.devices, "_write", full)
        with pytest.raises(OSError, match="full"):
            store.reads(token)
    assert store.reads(store.first)


class _Before(BaseModel):
    """How an hz without this renewal reads a paired device's widget; its fence takes no word it doesn't know."""

    class Widget(BaseModel):
        sha256: str
        owner: str
        workspace: str
        expires: AwareDatetime

    class Fence(BaseModel):
        class Receipt(BaseModel):
            model_config = ConfigDict(extra="forbid")
            attempt: str
            operation: str
            previous_revision: str
            commitment: str | None
            revision: str
            expires: AwareDatetime | None

        model_config = ConfigDict(extra="forbid")
        epoch: str
        revision: str
        initial_revision: str
        owner: str
        workspace: str
        receipt: Receipt | None

    id: str
    widget: Widget
    widget_fence: Fence


def test_an_older_hz_still_reads_the_file_and_the_new_credential(store):
    token = credential()
    store.renew(store.first, token)
    [kept] = json.loads(store.devices.path.read_text())
    assert kept["widget"]["replaced"], "the file of the moment in which it could go wrong"
    before = _Before.model_validate(kept)
    assert before.widget.sha256 == digest(token) == before.widget_fence.receipt.commitment
    assert before.widget_fence.receipt.operation == "issue"


def test_an_older_hz_that_writes_before_the_first_use_ends_the_one_before(store):
    """It keeps only the words it knows, so the replaced credential is gone from the file; the new one reads on."""
    token = credential()
    store.renew(store.first, token)
    [kept] = json.loads(store.devices.path.read_text())
    kept["widget"] = _Before.Widget.model_validate(kept["widget"]).model_dump(mode="json")
    store.devices.path.write_text(json.dumps([kept]))
    assert [store.reads(each) for each in (store.first, token)] == [False, True]
    assert store.reads(token), "a refused one takes nothing from the new one"


class Page:
    """The same through the web head; `held` is what the widget reads with."""

    def __init__(self, make_kernel) -> None:
        self.harness = WebHarness(make_kernel(builtins=True), token=SESSION, port=8000)
        self.client = self.harness.client()
        paired = self.client.post("/api/_web/device", headers={"Authorization": f"Bearer {SESSION}"}, json={}).json()
        self.device = {"Authorization": f"Bearer {paired['token']}"}
        self.held = credential()
        self.workspace = ""
        self.by_page(self.held)

    def by_page(self, token: str, operation: str = "issue"):
        fence = self.client.post("/api/_web/widget-fence", headers=self.device).json()
        self.workspace = fence["workspace_id"]
        answer = self.client.post(
            "/api/_web/widget-fenced-credential", headers=self.device, json=self.request(fence, token, operation)
        )
        assert answer.status_code == 200, answer.text

    @staticmethod
    def request(fence, token: str, operation: str = "issue"):
        return {
            "epoch": fence["epoch"],
            "revision": fence["revision"],
            "attempt": secrets.token_hex(16),
            "operation": operation,
            "commitment": digest(token) if operation == "issue" else None,
        }

    def ask(self, held: str = "", **body):
        return self.client.post(RENEW, content=json.dumps(body).encode(), headers=self.with_it(held or self.held))

    def renewed(self) -> str:
        token = credential()
        answer = self.ask(**self.request(self.ask(operation="status").json(), token))
        assert answer.status_code == 200, answer.text
        return token

    def with_it(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "X-Hz-Workspace-Id": self.workspace}

    def reads(self, token: str) -> int:
        return self.client.get("/api/_web/widget-snapshot", headers=self.with_it(token)).status_code


@pytest.fixture
def page(make_kernel, monkeypatch) -> Page:
    monkeypatch.setenv("HZ_FEATURES", f"{FEATURE},{ATTENTION}")
    return Page(make_kernel)


def test_the_widget_renews_and_hears_until_when(page):
    token = credential()
    renewed = page.ask(**page.request(page.ask(operation="status").json(), token))
    assert renewed.status_code == 200, renewed.text
    assert renewed.headers["cache-control"] == "no-store"
    answer = renewed.json()
    ends, open_by = (datetime.fromisoformat(answer[name]) for name in ("expires_at", "open_by"))
    now = datetime.now(UTC)
    assert timedelta(days=2, hours=23) < ends - now <= RENEWED_FOR
    assert timedelta(days=12, hours=23) < open_by - now <= RENEWED_UNOPENED
    assert token not in renewed.text
    assert [page.reads(token), page.reads(page.held)] == [200, 401]


def test_who_may_not_renew(page):
    status = {"operation": "status"}
    assert page.client.post(RENEW, json=status).status_code == 401
    assert page.client.post(RENEW, json=status, headers=page.device).status_code == 401, "the pairing's own token"
    assert page.ask(credential(), **status).status_code == 401
    assert page.ask(**status, more=1).status_code == 400
    assert page.ask(**status, pad="x" * 5000).status_code == 413
    page.by_page("", operation="revoke")
    assert page.ask(**status).status_code == 401, "what the page took back"


OPENS = {
    ("GET", "/api/_web/widget-snapshot"),
    ("GET", "/api/_web/widget-cards"),
    ("GET", "/api/_web/widget-card"),
    ("GET", "/api/_web/widget-picture"),
    ("GET", "/api/_web/attention"),
    ("POST", RENEW),
}


@pytest.mark.parametrize("path", sorted(path for method, path in OPENS if method == "GET"))
def test_the_first_use_on_any_way_ends_the_one_before(page, path):
    token = page.renewed()
    page.client.get(path, headers=page.with_it(token))
    assert page.reads(page.held) == 401
    assert page.reads(token) == 200


def _ways(app, before: str = ""):
    for route in app.routes:
        if isinstance(route, APIRoute):
            yield from ((method, before + route.path) for method in route.methods)
        elif (inner := getattr(route, "app", None)) and hasattr(inner, "routes"):
            yield from _ways(inner, before + route.path)


def test_a_renewed_credential_opens_these_ways_and_no_other(page):
    token = page.renewed()
    assert page.reads(token) == 200
    ways = {way for way in _ways(page.harness.app) if "{" not in way[1]}
    assert ways >= OPENS
    opened = set()
    for method, path in ways:
        # The renewal reads its body first, so only a whole question shows whether the credential opens it.
        body = None if method == "GET" else {"operation": "status"} if path == RENEW else {}
        without = page.client.request(method, path, json=body)
        having = page.client.request(method, path, json=body, headers=page.with_it(token))
        if without.status_code in {401, 403} and having.status_code not in {401, 403}:
            opened.add((method, path))
    assert opened == OPENS


def test_switched_off_there_is_no_renewal(page, monkeypatch):
    monkeypatch.setenv("HZ_NATIVE_WIDGETS", "false")
    assert page.ask(operation="status").status_code == 404
