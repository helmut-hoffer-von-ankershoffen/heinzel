"""Removing a paired device ends what it still has open: its terminal, its event streams; a token's MCP streams too."""

import asyncio
import contextlib
import errno
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import anyio
import pytest
from starlette.testclient import TestClient

from heinzel import HeinzelError, Kernel, Module, Notifications
from heinzel.heads import web
from heinzel.heads.web import _pairing
from heinzel.heads.web._pairing import end_unused
from heinzel.heads.web._sign_ins import SignIns
from heinzel.kernel import CurrentUser
from heinzel.modules.system.client import Devices, McpTokens
from heinzel.services.core import _heinzel_news
from heinzel.services.core._paired_devices import DevicesUnavailableError
from heinzel.testing import scaled
from heinzel.testing.transports import CliHarness, WebHarness

pytestmark = pytest.mark.integration

TOKEN = "t" * 43
ORIGIN = "http://testserver"
AT_ONCE = scaled(5)


@pytest.fixture
def released() -> threading.Event:
    return threading.Event()


@pytest.fixture
def world(make_kernel, monkeypatch, tmp_path, released):
    """The app, its devices, and the same store as another process sees it (`hz ui serve --revoke`)."""
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(web._kit, "LOOPBACK", web._kit.LOOPBACK | {"testserver"})
    slow = Module("slow", "Test-only operations.")

    @slow.operation(read_only=False)
    def wait() -> str:
        """Take as long as the test does."""
        released.wait(scaled(60))
        return "done"

    harness = WebHarness(make_kernel(builtins=True, slow=slow), token=TOKEN)
    elsewhere = Devices(harness.devices.directory)

    def finish() -> None:
        released.set()
        elsewhere.revoke("all")  # ends what a test left open

    yield harness.app, harness.devices, elsewhere, finish
    finish()


@contextlib.contextmanager
def shell(app, token: str):
    with TestClient(app).websocket_connect("/api/terminal", headers={"origin": ORIGIN}) as socket:
        socket.send_text(json.dumps({"token": token}))
        yield socket


def answers(socket, number: int) -> bool:
    socket.send_bytes(f"echo is-$(({number}+1))-\n".encode())
    seen = b""
    while f"is-{number + 1}-".encode() not in seen:
        seen += socket.receive().get("bytes") or b""
    return True


@contextlib.contextmanager
def readers(finish):
    """Start readers of streams, and end them all before the client closes; what broke one is this test's failure.

    A reader left alone breaks in the middle of the next test, which then fails without a word of why.
    """
    threads: list[threading.Thread] = []
    broken: list[BaseException] = []

    def start(read, *args) -> None:
        def run() -> None:
            try:
                read(*args)
            except BaseException as exc:  # noqa: BLE001 - raised again below, in the test's own thread
                broken.append(exc)

        threads.append(threading.Thread(target=run, daemon=True))
        threads[-1].start()

    try:
        yield start
    finally:
        finish()
        for thread in threads:
            thread.join(AT_ONCE)
    assert not any(thread.is_alive() for thread in threads), "a stream is still open"
    if broken:
        raise broken[0]


def closing(socket) -> dict[str, object]:
    """The close of `socket`, or nothing when it is still open after `AT_ONCE`."""
    found: dict[str, object] = {}
    done = threading.Event()

    def read() -> None:
        while (message := socket.receive())["type"] != "websocket.close":
            pass
        found.update(message)
        done.set()

    threading.Thread(target=read, daemon=True).start()
    done.wait(AT_ONCE)
    return found


@pytest.mark.skipif(os.name != "posix", reason="the terminal needs a POSIX pseudo-terminal")
def test_a_removed_devices_terminal_closes_at_once_and_every_other_stays(world):
    app, devices, elsewhere, _ = world
    lost, lost_token = devices.pair("Lost phone")
    _, kept_token = devices.pair("Kept phone")
    with shell(app, TOKEN) as mine, shell(app, kept_token) as kept, shell(app, lost_token) as gone:
        assert answers(mine, 1)
        assert answers(kept, 1)
        assert answers(gone, 1)
        assert [device.name for device in elsewhere.revoke(lost.id)] == ["Lost phone"]
        close = closing(gone)
        assert close.get("code") == 1008, "the terminal is still open"
        assert "This sign-in ended." in str(close["reason"])
        assert answers(mine, 2)
        assert answers(kept, 2)


@pytest.mark.parametrize(
    ("method", "path"), [("GET", "/api/system/notify/stream"), ("POST", "/api/stream/slow/wait")], ids=["events", "run"]
)
def test_a_removed_devices_event_stream_ends_at_once(world, method, path):
    app, devices, elsewhere, finish = world
    lost, lost_token = devices.pair("Lost phone")
    _, kept_token = devices.pair("Kept phone")
    ended: dict[str, threading.Event] = {name: threading.Event() for name in ("lost", "kept")}

    def read(client: TestClient, name: str, token: str) -> None:
        headers = {"origin": ORIGIN, "authorization": f"Bearer {token}"}
        assert client.request(method, path, headers=headers).status_code == 200
        ended[name].set()

    with TestClient(app) as client, readers(finish) as start:  # one event loop, as the server has
        for name, token in (("lost", lost_token), ("kept", kept_token)):
            start(read, client, name, token)
        assert not ended["lost"].wait(scaled(1.5))  # it is open
        elsewhere.revoke(lost.id)
        assert ended["lost"].wait(AT_ONCE)
        assert not ended["kept"].is_set()


def test_a_removed_device_hears_nothing_more_of_the_heinzels(world, make_kernel):
    """The news carry names and looks now: they end with the stream, however often something changes."""
    app, devices, elsewhere, finish = world
    lost, lost_token = devices.pair("Lost phone")
    root, heard = make_kernel(builtins=True).resolve(CurrentUser).directory.parent, dict[str, str]()
    ended = {name: threading.Event() for name in ("lost", "mine")}

    def read(client: TestClient, name: str, token: str) -> None:
        heard[name] = client.get("/api/system/notify/stream", headers=bearer(token)).text
        ended[name].set()

    with TestClient(app) as client, readers(finish) as start:
        for name, token in (("lost", lost_token), ("mine", TOKEN)):
            start(read, client, name, token)
        assert not ended["lost"].wait(scaled(1))
        before = _heinzel_news.tell(root, "", "notes")
        assert not ended["lost"].wait(scaled(1))
        elsewhere.revoke(lost.id)
        assert ended["lost"].wait(AT_ONCE)
        after = _heinzel_news.tell(root, "", "notes")
        assert not ended["mine"].wait(scaled(1))
    assert f'"mark":"{before}"' in heard["lost"]
    assert f'"mark":"{after}"' not in heard["lost"]


def bearer(token: str) -> dict[str, str]:
    return {"origin": ORIGIN, "authorization": f"Bearer {token}"}


def signed_in(client: TestClient, name: str, *, link: str | None = None) -> tuple[str, str, str]:
    """A page opened with a link of its own that pairs, as the app does: its session, device id and device token."""
    session = link or client.post("/api/_web/link", headers=bearer(TOKEN)).json()["token"]
    paired = client.post("/api/_web/device", headers=bearer(session), json={"name": name}).json()
    return session, paired["id"], paired["token"]


@pytest.mark.skipif(os.name != "posix", reason="the terminal needs a POSIX pseudo-terminal")
def test_the_sign_in_of_a_removed_device_stops_at_once_with_what_runs_on_it(world):
    app, _, elsewhere, _ = world
    client = TestClient(app)
    lost, device, _ = signed_in(client, "Lost phone")
    kept, _, _ = signed_in(client, "Kept phone")
    info = "/api/system/info"
    assert client.get(info, headers=bearer(lost)).status_code == 200
    with shell(app, lost) as gone, shell(app, kept) as stays, shell(app, TOKEN) as mine:
        assert all(answers(each, 1) for each in (gone, stays, mine))
        elsewhere.revoke(device)
        assert client.get(info, headers=bearer(lost)).status_code == 401
        assert client.post("/api/_web/device", headers=bearer(lost), json={"name": "again"}).status_code == 401
        assert closing(gone).get("code") == 1008
        assert all(answers(each, 2) for each in (stays, mine))
    for token in (kept, TOKEN):
        assert client.get(info, headers=bearer(token)).status_code == 200


@pytest.mark.skipif(os.name != "posix", reason="the terminal needs a POSIX pseudo-terminal")
def test_an_app_that_kept_the_links_own_session_has_nothing_left_and_can_not_pair_again(world):
    """A phone's app keeps the session it was opened with and calls with it first."""
    app, _, elsewhere, _ = world
    client = TestClient(app)
    phone = client.post("/api/_web/device", headers=bearer(TOKEN), json={"name": "Lost iPhone"}).json()
    with shell(app, TOKEN) as page:
        assert answers(page, 1)
        elsewhere.revoke(phone["id"])
        assert closing(page).get("code") == 1008
    assert client.get("/api/system/info", headers=bearer(TOKEN)).status_code == 401
    with shell(app, TOKEN) as again:
        assert closing(again).get("code") == 1008
    assert client.post("/api/_web/device", headers=bearer(TOKEN), json={"name": "Lost iPhone"}).status_code == 401
    assert elsewhere.paired() == []


def test_a_stream_opened_before_the_page_paired_ends_with_it(world):
    """The page follows its notices while it still pairs, with the session."""
    app, _, elsewhere, finish = world
    ended = threading.Event()
    with TestClient(app) as client, readers(finish) as start:

        def read() -> None:
            client.get("/api/system/notify/stream", headers=bearer(TOKEN))
            ended.set()

        start(read)
        assert not ended.wait(scaled(1))
        phone = client.post("/api/_web/device", headers=bearer(TOKEN), json={"name": "Browser"}).json()
        assert not ended.wait(scaled(1.5))
        elsewhere.revoke(phone["id"])
        assert ended.wait(AT_ONCE)


def test_an_app_that_only_ever_calls_with_its_session_stays_paired(tmp_path):
    now = [datetime(2026, 12, 1, tzinfo=UTC)]
    devices = Devices(tmp_path / "web", clock=lambda: now[0])

    def seconds() -> float:
        return now[0].timestamp()

    links = SignIns(TOKEN, devices, clock=seconds)
    phone, _ = devices.pair("Phone")
    session = links.accept(TOKEN)
    assert session is not None
    links.holds(session, phone.id)
    for _ in range(4):
        now[0] += timedelta(days=20)
        assert links.accept(TOKEN) == session
    now[0] += timedelta(days=31)
    assert links.accept(TOKEN) is None


def test_a_page_that_is_paired_already_says_so_for_a_new_link(world):
    app, _, elsewhere, _ = world
    client = TestClient(app)
    _, device, token = signed_in(client, "Phone")
    again = client.post("/api/_web/link", headers=bearer(TOKEN)).json()["token"]
    assert client.put("/api/_web/device", headers=bearer(again), json={"token": "hzd_wrong"}).status_code == 403
    assert client.put("/api/_web/device", headers=bearer(token), json={"token": token}).status_code == 403
    assert client.put("/api/_web/device", headers=bearer(again), json={"token": token}).json()["id"] == device
    elsewhere.revoke(device)
    assert client.get("/api/system/info", headers=bearer(again)).status_code == 401


def test_only_the_mac_app_itself_makes_a_sign_in_for_other_devices(world):
    """Its own session goes on when that shared one is removed; whoever comes through a proxy pairs for itself."""
    app, _, elsewhere, _ = world
    client, info = TestClient(app), "/api/system/info"
    shared = client.post("/api/_web/device", headers=bearer(TOKEN), json={"name": "iCloud sign-in"}).json()
    elsewhere.revoke(shared["id"])
    assert client.get(info, headers=bearer(TOKEN)).status_code == 200
    far = bearer(TOKEN) | {"x-forwarded-for": "100.64.0.7"}
    claimed = client.post("/api/_web/device", headers=far, json={"name": "iCloud sign-in"}).json()
    elsewhere.revoke(claimed["id"])
    assert client.get(info, headers=bearer(TOKEN)).status_code == 401


def test_a_device_token_makes_no_link(world):
    app, devices, _, _ = world
    _, token = devices.pair("Phone")
    assert TestClient(app).post("/api/_web/link", headers=bearer(token)).status_code == 403


def test_access_tokens_made_on_a_device_are_revoked_with_it(make_kernel, monkeypatch):
    monkeypatch.setattr(web._kit, "LOOPBACK", web._kit.LOOPBACK | {"testserver"})
    harness = WebHarness(make_kernel(builtins=True), token=TOKEN)
    client, tokens = TestClient(harness.app), harness.mcp_tokens
    session, device, own = signed_in(client, "Phone")
    _, old = tokens.create("old-agent", "write")
    _, here = tokens.create("terminal", "read", made_on="cli")
    made = [
        client.post("/api/_web/mcp/tokens", headers=bearer(who), json={"actor": actor, "scope": "read"}).json()
        for who, actor in ((own, "codex"), (session, "cursor"))
    ]
    assert [entry["made_on"] for entry in made] == [f"device:{device}"] * 2
    asked = client.get("/api/_web/device", headers=bearer(own)).json()
    assert [entry["actor"] for entry in asked["tokens"]] == ["codex", "cursor"]
    assert [entry["actor"] for entry in asked["unknown"]] == ["old-agent"]
    assert client.get("/api/_web/device", headers=bearer(session)).status_code == 403
    Devices(harness.devices.directory).revoke(device)  # by a process that knows nothing of the tokens
    assert [tokens.verify(entry["token"])[1] for entry in made] == ["unknown", "unknown"]
    assert [tokens.verify(token)[1] for token in (old, here)] == ["ok", "ok"]


def test_unpairing_in_the_app_revokes_them_in_the_store_too(make_kernel, monkeypatch):
    monkeypatch.setattr(web._kit, "LOOPBACK", web._kit.LOOPBACK | {"testserver"})
    harness = WebHarness(make_kernel(builtins=True), token=TOKEN)
    client = TestClient(harness.app)
    session, _, own = signed_in(client, "Phone")
    client.post("/api/_web/mcp/tokens", headers=bearer(own), json={"actor": "codex", "scope": "read"})
    harness.mcp_tokens.create("old-agent", "write")
    assert len(client.request("DELETE", "/api/_web/device", headers=bearer(session)).json()["revoked"]) == 0
    assert len(client.request("DELETE", "/api/_web/device", headers=bearer(own)).json()["revoked"]) == 1
    assert [token.actor for token in harness.mcp_tokens.tokens()] == ["old-agent"]
    assert client.get("/api/system/info", headers=bearer(session)).status_code == 401


@pytest.mark.parametrize("answer", ["n", "y"])
def test_the_command_line_asks_first_and_names_what_goes_and_what_stays(make_kernel, monkeypatch, tmp_path, answer):
    devices, tokens = Devices(tmp_path / "web"), McpTokens(tmp_path / "mcp")
    monkeypatch.setattr(web, "devices_for_user", lambda: devices)
    monkeypatch.setattr(web, "tokens_for_user", lambda: tokens)
    monkeypatch.setattr("heinzel.heads.cli._command.has_terminal", lambda: True)
    phone, _ = devices.pair("Lost phone")
    for actor in ("codex", "cursor"):
        tokens.create(actor, "write", made_on=f"device:{phone.id}")
    tokens.create("old-agent", "read")
    command = CliHarness(make_kernel(builtins=True))
    done = command.invoke(["ui", "serve", "--revoke", phone.id], stdin=answer + "\n")
    said = " ".join(done.output.split())
    assert "Removing Lost phone signs it out at once" in said
    assert "2 access tokens made there are revoked with it: codex (write), cursor (write)." in said
    assert "1 access token of unknown origin stays: old-agent (read)." in said
    assert done.exit_code == (0 if answer == "y" else 1)
    assert [token.actor for token in tokens.tokens()] == (
        ["old-agent"] if answer == "y" else ["codex", "cursor", "old-agent"]
    )
    assert len(devices.paired()) == (0 if answer == "y" else 1)


@pytest.fixture
def stuck():
    """Every change of the list of devices fails from here on, as on a full or read-only disk."""

    def stick(error: OSError) -> None:
        def replace(*_: object) -> None:
            raise error

        patched.setattr(Devices, "_replace", staticmethod(replace))

    with pytest.MonkeyPatch.context() as patched:  # over before `world` ends, which removes what is left
        yield stick


@pytest.mark.parametrize("error", [OSError(errno.ENOSPC, "No space left on device"), PermissionError(13, "Read-only")])
def test_a_removal_that_cant_be_saved_says_so_everywhere_and_removes_nothing(
    world, stuck, make_kernel, monkeypatch, error
):
    app, devices, _, _ = world
    tokens = McpTokens(devices.directory)
    monkeypatch.setattr(web, "devices_for_user", lambda: devices)
    monkeypatch.setattr(web, "tokens_for_user", lambda: tokens)
    client = TestClient(app)
    session, device, own = signed_in(client, "Lost phone")
    _, agent = tokens.create("codex", "write", made_on=f"device:{device}")
    stuck(error)
    refused = client.delete("/api/_web/device?whole=true", headers=bearer(own))
    assert refused.status_code == 503
    said = [refused.json()["error"]]
    for which in (device, "all"):
        done = CliHarness(make_kernel(builtins=True)).invoke(["ui", "serve", "--revoke", which])
        assert done.exit_code == 1
        said.append(" ".join(done.output.split()))
        assert "Unpaired" not in done.output
    for words in said:
        assert "Nothing was removed" in words
        assert error.strerror in words
        assert "The device can still get in." in words
    assert [d.id for d in devices.paired()] == [device]
    assert tokens.verify(agent)[1] == "ok"
    for token in (session, own):
        assert client.get("/api/system/info", headers=bearer(token)).status_code == 200


def test_only_the_file_of_the_access_tokens_is_stuck(world, monkeypatch):
    app, devices, _, _ = world
    client, tokens = TestClient(app), McpTokens(devices.directory)
    _, device, own = signed_in(client, "Lost phone")
    _, agent = tokens.create("codex", "write", made_on=f"device:{device}")

    def full(*_: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(McpTokens, "_write", full)
    assert client.delete("/api/_web/device?whole=true", headers=bearer(own)).json()["revoked"] == [device]
    assert tokens.verify(agent)[1] == "unknown"  # refused without its device


@pytest.fixture(params=["no free handles", "damaged"])
def unreadable(request):
    """The list of devices can't be read inside this block."""

    @contextlib.contextmanager
    def block(devices: Devices):
        good, real = devices.path.read_bytes(), CurrentUser.open_private

        def busy(folder: int, name: str, flags: int) -> int:
            if name == devices.path.name:
                raise OSError(errno.EMFILE, "Too many open files")
            return real(folder, name, flags)  # a class method, bound already

        with pytest.MonkeyPatch.context() as patched:
            if request.param == "damaged":
                devices.path.write_bytes(b"damaged")
            else:
                patched.setattr(CurrentUser, "open_private", staticmethod(busy))
            yield
        devices.path.write_bytes(good)

    return block


@pytest.mark.skipif(os.name != "posix", reason="the terminal needs a POSIX pseudo-terminal")
def test_while_the_list_cant_be_read_every_route_says_so_and_none_says_unpaired(world, unreadable):
    app, devices, _, _ = world
    client = TestClient(app)
    session, device, own = signed_in(client, "Phone")
    with unreadable(devices):
        answers_ = {
            "unpair": client.delete("/api/_web/device?whole=true", headers=bearer(own)),
            "an old key goes": client.delete("/api/_web/device", headers=bearer(own)),
            "what it holds": client.get("/api/_web/device", headers=bearer(own)),
            "lifecycle": client.get("/api/lifecycle", headers=bearer(own)),
            "an operation": client.get("/api/system/info", headers=bearer(own)),
            "the widget's key": client.post("/api/_web/widget-credential", headers=bearer(own)),
            "a key nobody knows": client.get("/api/lifecycle", headers=bearer("hzd_unknown")),
            "pair": client.post("/api/_web/device", headers=bearer(session), json={"name": "Another"}),
            "who I am": client.put("/api/_web/device", headers=bearer(session), json={"token": own}),
        }
        for route, answer in answers_.items():
            assert (route, answer.status_code) == (route, 503)
            assert "can't read its list of paired devices right now" in answer.json()["error"], route
        with shell(app, own) as pad:
            close = closing(pad)
        assert (close.get("code"), "can't read its list" in str(close.get("reason"))) == (1013, True)
        assert client.get("/api/lifecycle", headers=bearer("neither")).status_code == 401  # no list is needed for that
    assert [d.id for d in devices.paired()] == [device]
    assert client.get("/api/lifecycle", headers=bearer(own)).status_code == 200
    assert client.delete("/api/_web/device?whole=true", headers=bearer(own)).json()["revoked"] == [device]
    assert client.get("/api/lifecycle", headers=bearer(own)).status_code == 401  # now it is


def test_a_list_that_cant_be_read_is_not_a_device_that_does_not_exist(make_kernel, monkeypatch, tmp_path):
    devices = Devices(tmp_path / "web")
    monkeypatch.setattr(web, "devices_for_user", lambda: devices)
    monkeypatch.setattr(web, "tokens_for_user", lambda: McpTokens(tmp_path / "mcp"))
    phone, _ = devices.pair("Lost phone")
    devices.path.write_text("damaged", encoding="utf-8")
    done = CliHarness(make_kernel(builtins=True)).invoke(["ui", "serve", "--revoke", phone.id])
    assert done.exit_code == 1
    assert "Nothing was removed" in done.output
    assert "No such device" not in done.output


@pytest.mark.parametrize("others", [False, True])
def test_removing_all_ends_a_link_nobody_opened_also_when_nothing_is_paired(world, make_kernel, monkeypatch, others):
    app, devices, _, _ = world
    monkeypatch.setattr(web, "devices_for_user", lambda: devices)
    monkeypatch.setattr(web, "tokens_for_user", lambda: McpTokens(devices.directory))
    client = TestClient(app)
    idle = client.post("/api/_web/link", headers=bearer(TOKEN)).json()["token"]
    phone = signed_in(client, "Phone")[0] if others else TOKEN
    done = CliHarness(make_kernel(builtins=True)).invoke(["ui", "serve", "--revoke", "all"])
    assert done.exit_code == 0, done.output
    assert "Every sign-in link made so far has ended too" in done.output
    for token in (idle, phone, TOKEN):
        assert client.get("/api/system/info", headers=bearer(token)).status_code == 401
    assert devices.paired() == []


def test_the_sixty_first_link_still_signs_a_new_phone_in(world):
    app, _, _, _ = world
    client = TestClient(app)
    _, _, browser = signed_in(client, "Safari on macOS")
    for _ in range(60):
        link = client.post("/api/_web/link", headers=bearer(TOKEN)).json()["token"]
        assert client.put("/api/_web/device", headers=bearer(link), json={"token": browser}).status_code == 200
    phone, _, _ = signed_in(client, "New iPhone")
    assert client.get("/api/system/info", headers=bearer(phone)).status_code == 200


def test_a_script_is_not_asked_and_still_told(make_kernel, monkeypatch, tmp_path):
    devices, tokens = Devices(tmp_path / "web"), McpTokens(tmp_path / "mcp")
    monkeypatch.setattr(web, "devices_for_user", lambda: devices)
    monkeypatch.setattr(web, "tokens_for_user", lambda: tokens)
    phone, _ = devices.pair("Lost phone")
    tokens.create("codex", "write", made_on=f"device:{phone.id}")
    done = CliHarness(make_kernel(builtins=True)).invoke(["ui", "serve", "--revoke", phone.id])
    assert done.exit_code == 0, done.output
    assert "Remove it?" not in done.output
    assert "1 access token made there is revoked with it: codex (write)." in done.output


def test_a_list_that_cannot_be_read_is_not_an_empty_one(make_kernel, monkeypatch, tmp_path):
    """Whoever lost a phone asks this in the fourth step of the guide: "none" would mean it is gone."""
    devices = Devices(tmp_path / "web")
    monkeypatch.setattr(web, "devices_for_user", lambda: devices)
    devices.pair("Lost phone")
    listed = CliHarness(make_kernel(builtins=True)).invoke(["ui", "serve", "--devices"])
    assert (listed.exit_code, "Lost phone" in listed.output) == (0, True)
    [store] = (tmp_path / "web").glob("devices*.json")
    store.write_bytes(b"\xff{")
    unread = CliHarness(make_kernel(builtins=True)).invoke(["ui", "serve", "--devices"])
    assert unread.exit_code == 1, unread.output
    assert "No devices are paired" not in unread.output
    assert "Not known:" in unread.output


@pytest.mark.parametrize("harm", ["a folder in its place", "damaged"])
def test_a_store_that_fails_after_it_was_opened_is_no_answer_either(tmp_path, harm):
    devices, tokens = Devices(tmp_path / "web"), McpTokens(tmp_path / "mcp")
    phone, _ = devices.pair("Phone")
    _, agent = tokens.create("codex", "write", made_on=f"device:{phone.id}")
    [store] = (tmp_path / "web").glob("devices*.json")
    store.unlink()
    store.mkdir(mode=0o700) if harm == "a folder in its place" else store.write_bytes(b"{")
    with pytest.raises(DevicesUnavailableError):
        tokens.verify(agent)


def test_a_browser_that_went_unused_ends_nobody_elses_shell_or_agent(make_kernel, monkeypatch, tmp_path):
    monkeypatch.setenv("HZ_SYSTEM_NOTIFY__DOCTOR", "true")  # the suite's isolation switches this kind off
    now = [datetime(2026, 12, 1, tzinfo=UTC)]
    devices = Devices(tmp_path / "web", clock=lambda: now[0])
    tokens = McpTokens(tmp_path / "mcp", clock=lambda: now[0])
    (old, old_token), (other_browser, _), (mac, _) = (
        devices.pair(name) for name in ("Chrome", "Firefox", "Heinzel on macOS")
    )
    _, agent = tokens.create("codex", "write", made_on=f"device:{old.id}")
    _, other = tokens.create("terminal", "read", made_on="cli")
    links = SignIns(TOKEN, devices)
    session = links.accept(TOKEN)
    assert session is not None
    for one in (old, other_browser, mac):  # all three opened the same link
        links.holds(session, one.id)
    kernel = make_kernel(builtins=True)
    everything = web.device_access(devices, tokens)
    for _ in range(33):
        now[0] += timedelta(days=1)
        devices.used(mac.id)
        assert links.still(session)
        assert tokens.verify(agent)[1] == "ok"
        end_unused(kernel, everything, links)
    assert devices.check(old_token) is None
    assert [device.id for device in devices.paired()] == [mac.id]
    [said] = [n for n in kernel.resolve(Notifications).recent(20) if "not used for 30 days" in n.title]  # one for both
    assert "Chrome, Firefox" in said.body
    assert "codex (write)" in said.body
    plan = everything.plan(mac.id)
    assert ([t.actor for t in plan.tokens], [t.actor for t in plan.unknown]) == ([], ["codex"])  # listed from now on
    everything.remove(mac.id)  # a person's removal still ends what it holds
    assert not links.still(session)
    assert [tokens.verify(token)[1] for token in (agent, other)] == ["ok", "ok"]


def test_a_person_removing_an_unused_device_ends_what_it_holds(tmp_path):
    now = [datetime(2026, 12, 1, tzinfo=UTC)]
    devices = Devices(tmp_path / "web", clock=lambda: now[0])
    tokens = McpTokens(tmp_path / "mcp", clock=lambda: now[0])
    old, _ = devices.pair("Chrome")
    _, agent = tokens.create("codex", "write", made_on=f"device:{old.id}")
    now[0] += timedelta(days=31)
    assert tokens.verify(agent)[1] == "ok"
    web.device_access(devices, tokens).remove(old.id)
    assert tokens.verify(agent)[1] == "unknown"


def test_a_look_that_fails_is_not_the_last_one(monkeypatch):
    looks = threading.Semaphore(0)

    def failing(*_: object) -> None:
        looks.release()
        raise ValueError

    monkeypatch.setattr(_pairing, "end_unused", failing)
    monkeypatch.setattr(_pairing, "FIRST_SECONDS", 0.01)
    monkeypatch.setattr(_pairing, "EVERY_SECONDS", 0.01)
    with _pairing.ending_unused(None, None, None):  # type: ignore[arg-type]
        assert all(looks.acquire(timeout=AT_ONCE) for _ in range(3))


@pytest.fixture
def ended(make_kernel, monkeypatch) -> tuple[Kernel, list[bool]]:
    """A kernel, and what its notices were told about unpaired devices."""
    monkeypatch.setenv("HZ_SYSTEM_NOTIFY__DOCTOR", "true")  # the suite's isolation switches this kind off
    kernel, told = make_kernel(builtins=True), []
    service = kernel.resolve(Notifications)
    monkeypatch.setattr(service, "device_unpaired", lambda *, last=False: told.append(last) or ["Old iPhone"])
    return kernel, told


def test_unpairing_in_the_app_ends_the_devices_pushes(ended, monkeypatch):
    kernel, told = ended
    monkeypatch.setattr(web._kit, "LOOPBACK", web._kit.LOOPBACK | {"testserver"})
    harness = WebHarness(kernel, token=TOKEN)
    client, devices = TestClient(harness.app), harness.devices
    tokens = [devices.pair(name)[1] for name in ("Phone", "Tablet")]
    for token in tokens:
        answer = client.request("DELETE", "/api/_web/device", headers={"authorization": f"Bearer {token}"})
        assert len(answer.json()["revoked"]) == 1
    assert told == [False, True]  # the second was the last one
    notices = [
        n for n in kernel.resolve(Notifications).recent(20) if n.title.startswith("An unpaired device may still")
    ]
    assert len(notices) == 1  # said once, though it held for both
    assert "Old iPhone" in notices[0].body
    assert "push-unregister" in notices[0].body


def test_unpairing_on_the_command_line_ends_them_and_names_what_it_cant_link(ended, monkeypatch, tmp_path):
    kernel, told = ended
    devices = Devices(tmp_path / "web")
    monkeypatch.setattr(web, "devices_for_user", lambda: devices)
    phone, _ = devices.pair("Phone")
    devices.pair("Tablet")
    done = CliHarness(kernel).invoke(["ui", "serve", "--revoke", phone.id])
    assert done.exit_code == 0, done.output
    assert told == [False]
    assert "Unpaired" in done.output
    assert "Old iPhone" in done.output
    assert "push-unregister" in done.output


def test_an_ordinary_answer_is_sent_whole(world):
    app, devices, _, _ = world
    _, token = devices.pair("Phone")
    answer = TestClient(app).get("/api/system/info", headers={"authorization": f"Bearer {token}"})
    assert answer.status_code == 200
    assert int(answer.headers["content-length"]) == len(answer.content)


async def _forever(scope, receive, send):
    """A stream that never ends by itself."""
    del scope, receive
    await send({"type": "http.response.start", "status": 200, "headers": []})
    while True:
        await send({"type": "http.response.body", "body": b".", "more_body": True})
        await asyncio.sleep(0.05)


def test_a_revoked_mcp_tokens_open_stream_ends_at_once(make_kernel, tmp_path):
    tokens = McpTokens(tmp_path / "mcp")
    record, token = tokens.create("codex", "read")
    endpoint = web.McpEndpoint(make_kernel(), tokens, web.Stopping(), enabled=lambda: True)
    endpoint._app = _forever
    sent: list[dict[str, object]] = []

    async def scenario() -> None:
        async def send(message):
            sent.append(message)

        headers = [(b"authorization", f"Bearer {token}".encode())]
        scope = {"type": "http", "method": "GET", "path": "/mcp", "headers": headers}
        stream = asyncio.create_task(endpoint(scope, None, send))
        await asyncio.sleep(1.3)
        assert not stream.done()
        McpTokens(tmp_path / "mcp").revoke(record.id)
        done, _ = await asyncio.wait({stream}, timeout=AT_ONCE)
        stream.cancel()
        assert done

    asyncio.run(scenario())
    assert sent[-1] == {"type": "http.response.body", "body": b"", "more_body": False}


def test_a_failing_app_and_a_request_somebody_cancels_stay_what_they_are():
    from heinzel.heads.web import _removed

    async def failing(scope, receive, send):
        del scope, receive, send
        raise ZeroDivisionError

    async def nothing(message) -> None:
        del message

    async def scenario() -> None:
        with pytest.raises(ZeroDivisionError):  # not an exception group
            await _removed.while_allowed(failing, {}, None, nothing, lambda: lambda: True)
        for _ in range(20):
            with anyio.move_on_after(0.02) as scope:  # the scope that cancels takes its own cancellation back
                await _removed.while_allowed(_forever, {}, None, nothing, lambda: lambda: True)
            assert scope.cancelled_caught

    anyio.run(scenario)


def test_busy_worker_threads_dont_delay_the_end():
    from heinzel.heads.web import _removed

    async def scenario() -> None:
        loop, busy = asyncio.get_running_loop(), threading.Event()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        held = loop.run_in_executor(None, busy.wait, scaled(30))
        try:
            await asyncio.wait_for(_removed.removed(lambda: False), AT_ONCE)
        finally:
            busy.set()
            await held

    asyncio.run(scenario())


@pytest.mark.parametrize("error", [HeinzelError, OSError, ValueError, KeyError])
def test_a_store_that_cant_be_read_ends_it_within_half_a_minute(monkeypatch, error):
    from heinzel.heads.web import _removed

    assert _removed.LOOK_SECONDS <= _removed.TRUST_SECONDS <= 30
    now = [0.0]
    looks: list[float] = []

    async def sleep(seconds: float) -> None:
        now[0] += seconds

    def unreadable() -> bool:
        looks.append(now[0])
        if now[0] < 5:
            return True
        msg = "The paired device store is damaged"
        raise error(msg)

    monkeypatch.setattr(_removed.asyncio, "sleep", sleep)
    asyncio.run(_removed.removed(unreadable, clock=lambda: now[0]))
    assert 30 <= looks[-1] <= 35
