"""Exercise the native prompt JavaScript against the real owner chat operations."""

import http.client
import json
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from heinzel import CurrentUser
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from heinzel.testing import process_hang, scaled
from heinzel.testing.transports import WebHarness
from tests.fixtures.local_http import LoopbackThreadingHTTPServer
from tests.integration.chat_test import AUTH, TOKEN, web_client
from tests.unit.modules.user_chat_test import FixtureConfig, fake_claude

pytestmark = pytest.mark.integration


def inbox_script(source: str) -> str:
    """The page script that writes the prompt to the Heinzel's inbox (Navigation.sendPrompt)."""
    body = source.split('let inbox = try await inspectWorkspace(in: workspace, arguments: arguments, body: """', 1)[1]
    return body.split('""") as? String', 1)[0]


def test_quick_chat_screenshot_is_in_the_same_chat_and_sent_only_with_a_receipt():
    source = Path("apple/App/Navigation.swift").read_text(encoding="utf-8")
    upload = source.split('let receipt = try? await inspectWorkspace(in: workspace, arguments: arguments, body: """', 1)
    body = upload[1].split('""") as? String', 1)[0]
    script = """
const assert = require("node:assert/strict");
const [upload, chat] = JSON.parse(process.argv[1]);
const Async = Object.getPrototypeOf(async function(){}).constructor;
const add = new Async("sessionID","content","options","fetch","destination","destinationID", upload);
const post = new Async("sessionID","requestID","prompt","device","options","fetch","screenshotID",chat);
const cfg = {headers:{}, redirect:"error"};
async function check() {
  const picture = "iVBORw0KGgo=";
  const target = "v1-" + "a".repeat(64);
  const id = await add("pip", picture, cfg, async (url, opts) => {
    assert.equal(url, "/api/heinzel/file-add");
    assert.deepEqual(JSON.parse(opts.body), {name:"Screenshot.png",content:picture,session_id:"pip",
      expected_goes_to:"A",expected_destination_id:target});
    assert.equal(opts.redirect, "error");
    return Response.json({id:"f-abcd23",kind:"picture",expected_goes_to:"A",expected_destination_id:target});
  },"A",target);
  assert.equal(id,"f-abcd23");
  for (const answer of [new Response("",{status:403}),Response.json({id:"f-abcd23",kind:"text"}),
    Response.json({id:"f-abcd23",kind:"picture"}),Response.json({id:"f-abcd23",kind:"picture",expected_goes_to:"B",expected_destination_id:target}),
    Response.json({id:"f-abcd23",kind:"picture",expected_goes_to:"A"}),
    Response.json({id:"f-abcd23",kind:"picture",expected_goes_to:"A",expected_destination_id:"v1-"+"b".repeat(64)})])
    assert.equal(await add("pip", picture, cfg, async () => answer, "A", target), null);
  const result = await post("pip","same","","",cfg,async (url, opts) => {
    assert.equal(url,"/api/heinzel/chat");
    assert.deepEqual(JSON.parse(opts.body), {session_id:"pip", request_id:"same", message:"",
      when_busy:"follow_up",things:[id]});
    return Response.json({session_id:"pip",request_id:"same",disposition:"queued",inbox_position:1});
  },id);
  assert.equal(result,"delivered");
}
check().catch(error => {console.error(error);process.exitCode=1;});
"""
    subprocess.run(["node", "-e", script, json.dumps([body, inbox_script(source)])], check=True, timeout=process_hang())


def test_live_work_checks_the_exact_accepted_request(make_kernel, tmp_path):
    """The isolated page check reads a real receipt and rejects another message or a different chat."""
    kernel = make_kernel(builtins=True)
    executable = fake_claude(tmp_path)
    kernel.bind(
        UserChatService,
        UserChatService(
            kernel.resolve(SessionCrud),
            kernel.resolve(CurrentUser),
            RunnerSnapshotService(),
            load=lambda: FixtureConfig(executable),
        ),
    )
    client = web_client(kernel, tmp_path)
    session = client.post("/api/heinzel/new-chat", headers=AUTH, json={"request_id": "new"}).json()["session_id"]
    query = {"session_id": session, "request_id": "one"}
    accepted = client.post(
        "/api/heinzel/chat", headers=AUTH, json={**query, "message": "Hello", "when_busy": "follow_up"}
    )
    assert accepted.status_code == 200
    response = client.get("/api/heinzel/chat-turn-state", headers=AUTH, params=query)
    assert response.status_code == 200
    source = Path("apple/App/Navigation.swift").read_text(encoding="utf-8")
    check = source.split("private func checkTurn(", 1)[1].split("\n    }\n", 1)[0]
    before, after = check.split("try? await inspectWorkspace", 1)
    assert "verifiedWorkspace(for: message)" in before
    assert "verifiedWorkspace(for: message)" in after
    assert "revision == documentRevision" in after
    assert "renewedActivation == activation" in after
    verified = source.split("private func verifiedWorkspace(", 1)[1].split("\n    }\n", 1)[0]
    assert "message.frameInfo.isMainFrame" in verified
    assert "message.webView === workspace" in verified
    assert "message.frameInfo.request.url.map(endpoint.owns)" in verified
    body = after.split('body: """', 1)[1].split('""") as? String', 1)[0]
    script = """
const assert = require("node:assert/strict");
const [receipt, body] = JSON.parse(process.argv[1]);
const check = new (Object.getPrototypeOf(async function(){}).constructor)(
  "session", "request", "options", "fetch", body);
const read = (change = {}, status = 200) =>
  check(receipt.session_id, receipt.request_id, {}, async path => {
    assert.equal(path, "/api/heinzel/chat-turn-state?session_id=" + receipt.session_id + "&request_id=one");
    return { status, ok: status === 200, json: async () => ({ ...receipt, ...change }) };
  });
(async () => {
  assert.equal(await read(), "received");
  assert.equal(await read({ session_id: "other" }), null);
  assert.equal(await read({ request_id: "older" }), null);
  assert.equal(await read({ status: "unresolved", running: true }), "working");
  assert.equal(await read({ status: "completed" }), "finished");
  assert.equal(await read({}, 403), "refused");
  assert.equal(await read({}, 503), null);
})();
"""
    subprocess.run(["node", "-e", script, json.dumps([response.json(), body])], check=True, timeout=process_hang())


def test_live_work_can_reach_a_new_chat_before_the_first_widget_refresh():
    """Keep the sealed receipt path independent of catalog publication and ordinary widget links fenced."""
    app = Path("apple/App")
    controller = (app / "LiveActivityController.swift").read_text(encoding="utf-8")
    turn = controller.split("func turn(_ state: WorkWatch.Turn", 1)[1].split("\n    }\n", 1)[0]
    assert "activation == capture.activation" in turn
    assert "watch.turn(" in turn
    assert "ActivityWidgetData.find(" not in turn
    destination = controller.split("func destination(_ ticket: UUID)", 1)[1].split("\n    }\n", 1)[0]
    assert "current.attributes.open(current.content.state)" in destination
    assert "current.activityState == .active" in destination
    assert "content.destination(ticket: ticket" in destination
    assert "ActivityWidgetData.find(" not in destination
    source = (app / "HeinzelApp.swift").read_text(encoding="utf-8")
    assert "queueShortcut(route, workTicket: ticket)" in source
    assert "openShortcut(request.route, workTicket: request.workTicket)" in source
    check = source.split("private func canOpenChat(", 1)[1].split("\n    }\n", 1)[0]
    ticket, regular = check.split("#endif", 1)
    assert "HeinzelChatRequest(id: id, workspaceScope: scope, workTicket: workTicket)" in source
    navigation = (app / "Navigation.swift").read_text(encoding="utf-8")
    dispatch = navigation.split("private func openInPlace(", 1)[1].split("let answer = try?", 1)[0]
    assert "permitsChat(request)" in dispatch.split("for _ in 0..<15", 1)[1]
    fallback = navigation.split("if await openInPlace(", 1)[1].split("workspace.load(URLRequest", 1)[0]
    assert "permitsChat(request)" in fallback
    assert "widgetWorkspaceScope == scope" in ticket
    assert "PhoneWork.shared.destination(workTicket)" in ticket
    assert "ActivityWidgetData.find(" not in ticket
    assert "ActivityWidgetData.find(scope: scope, id: id) != nil" in regular


def native_outcome(status: int, answer: dict, session: str, request_id: str) -> str:
    """NativeChatAnswer's reading of an answer-chat response."""
    if status in {401, 403}:
        return "sign-in"
    confirmed = (
        200 <= status < 300
        and answer.get("session_id") == session
        and answer.get("request_id") == request_id
        and (answer.get("message") or {}).get("role") == "assistant"
    )
    return "accepted" if confirmed else "unconfirmed"


def test_native_prompt_dispatch_and_lost_answer_recovery(make_kernel, tmp_path):
    kernel = make_kernel(builtins=True)
    crud = kernel.resolve(SessionCrud)
    executable = fake_claude(tmp_path)
    kernel.bind(
        UserChatService,
        UserChatService(
            crud, kernel.resolve(CurrentUser), RunnerSnapshotService(), load=lambda: FixtureConfig(executable)
        ),
    )
    client = web_client(kernel, tmp_path)
    created = client.post("/api/heinzel/new-chat", headers=AUTH, json={"request_id": "new"})
    assert created.status_code == 200
    session = created.json()["session_id"]
    source = "\n".join(
        Path(f"apple/App/{n}.swift").read_text(encoding="utf-8")
        for n in ["WorkspaceView", "NativePrompt", "TitleBarDragLayout", "Navigation"]
    )
    body = inbox_script(source)
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            calls.append((self.path, json.loads(data)))
            response = client.post(self.path, headers={**AUTH, "Content-Type": "application/json"}, content=data)
            self.send_response(response.status_code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(response.content)

        def log_message(self, *_args):
            pass

    server = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    script = """
const [body, base, sessionID, requestID, loseReply] = JSON.parse(process.argv[1]);
const realFetch = globalThis.fetch;
const fetch = async (path, options) => {
  const response = await realFetch(base + path, options);
  if (loseReply && path.endsWith(loseReply)) throw new Error('lost response');
  return response;
};
const run = new (Object.getPrototypeOf(async function(){}).constructor)(
  'sessionID', 'requestID', 'prompt', 'device', 'options', 'fetch', 'screenshotID', body);
run(sessionID, requestID, 'Hello', {'X-Heinzel-Screen': 'mac-app'}, {headers: {}}, fetch, '')
  .then(result => console.log(result)).catch(() => console.log('unconfirmed'));
"""

    def run(request_id, lose_reply=""):
        args = [body, f"http://127.0.0.1:{server.server_port}", session, request_id, lose_reply]
        inbox = subprocess.run(
            ["node", "-e", script, json.dumps(args)], check=True, capture_output=True, text=True, timeout=process_hang()
        ).stdout.strip()
        if inbox != "delivered":
            return inbox
        # The app, not the page, waits for the reply (NativeChatAnswer): the same call, made the same way.
        payload = json.dumps({"session_id": session, "request_id": request_id}).encode()
        calls.append(("/api/heinzel/answer-chat", json.loads(payload)))
        answer = client.post(
            "/api/heinzel/answer-chat", headers={**AUTH, "Content-Type": "application/json"}, content=payload
        )
        if lose_reply == "/answer-chat":
            return "unconfirmed"
        return native_outcome(answer.status_code, answer.json(), session, request_id)

    try:
        assert run("first") == "accepted"
        assert [path for path, _ in calls] == ["/api/heinzel/chat", "/api/heinzel/answer-chat"]
        assert run("second", lose_reply="/answer-chat") == "unconfirmed"
        assert run("second") == "accepted"
        assert all(call["request_id"] == "second" for _, call in calls[2:])
        assert run("third", lose_reply="/chat") == "unconfirmed"
        assert run("third") == "accepted"
        assert (tmp_path / "model-calls").read_text() == "xxxxxx"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_a_reply_completes_after_the_client_goes_away(make_kernel, tmp_path):
    """Open chat reloads the page; the menu bar panel closes: the host still finishes the turn and the chat shows it."""
    kernel = make_kernel(builtins=True)
    crud = kernel.resolve(SessionCrud)
    executable = fake_claude(tmp_path, pause=scaled(1.5))
    kernel.bind(
        UserChatService,
        UserChatService(
            crud, kernel.resolve(CurrentUser), RunnerSnapshotService(), load=lambda: FixtureConfig(executable)
        ),
    )
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    (tmp_path / "index.html").write_text("<!doctype html>", encoding="utf-8")
    app = WebHarness(kernel, port=port, token=TOKEN, static=tmp_path).app
    client = TestClient(app, base_url=f"http://127.0.0.1:{port}")
    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + scaled(10)
        while not server.started:
            assert time.monotonic() < deadline, "the server did not start"
            time.sleep(scaled(0.05))
        session = client.post("/api/heinzel/new-chat", headers=AUTH, json={"request_id": "new"}).json()["session_id"]
        accepted = client.post(
            "/api/heinzel/chat",
            headers=AUTH,
            json={"session_id": session, "request_id": "gone", "message": "Hello", "when_busy": "follow_up"},
        )
        assert accepted.status_code == 200
        # The app's answer request, cut off while the model still works: the connection simply closes.
        body = json.dumps({"session_id": session, "request_id": "gone"})
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=scaled(5))
        connection.request("POST", "/api/heinzel/answer-chat", body, {**AUTH, "Content-Type": "application/json"})
        while not (tmp_path / "model-calls").exists():
            assert time.monotonic() < deadline + scaled(10), "the turn never reached the model"
            time.sleep(scaled(0.05))
        connection.close()
        # The chat page polls the session while a message waits for its answer; the reply lands there.
        snapshot: dict = {}
        deadline = time.monotonic() + scaled(30)
        while time.monotonic() < deadline:
            snapshot = client.get("/api/heinzel/session", headers=AUTH, params={"session_id": session}).json()
            if snapshot.get("queue_head") is None and snapshot["messages"][-1]["role"] == "assistant":
                break
            time.sleep(scaled(0.1))
        assert snapshot["queue_head"] is None
        assert snapshot["messages"][-1]["role"] == "assistant"
        # Asking again returns the recorded reply; the turn never runs twice.
        again = client.post(
            "/api/heinzel/answer-chat", headers=AUTH, json={"session_id": session, "request_id": "gone"}
        )
        assert native_outcome(again.status_code, again.json(), session, "gone") == "accepted"
        assert (tmp_path / "model-calls").read_text() == "xx"
    finally:
        server.should_exit = True
        thread.join(scaled(10))
