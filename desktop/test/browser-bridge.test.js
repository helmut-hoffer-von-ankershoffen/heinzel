import assert from "node:assert/strict";
import test from "node:test";
import { BridgeError } from "../src/browser-agent.js";
import { BRIDGE_PATH, BRIDGE_TOKEN_ENV, PATIENCE_MS, bridgeProof, createBrowserBridge, newBridgeToken } from "../src/browser-bridge.js";

const AGENT = { id: "chat-1", name: "Ada", kind: "heinzel" };
const THEIRS = "h".repeat(43);
const SESSION = "s".repeat(40);

function fixture({ handle = async () => ({}), unknown, connection = () => ({ origin: "http://127.0.0.1:8737", token: SESSION }) } = {}) {
  const sockets = [], timers = [], handled = [];
  let listener = null;
  let offered = "";
  const token = () => offered.split("\n")[0];
  const attach = (taken = true) => { offered = bridge.offer(); bridge.registered(taken); return token(); };
  const bridge = createBrowserBridge({
    connection, unknown,
    engine: { handle: (call) => { handled.push(call); return handle(call); } },
    listen: (added) => { listener = added; return () => { listener = null; }; },
    open: (url, origin) => {
      const handlers = {};
      const socket = { url, origin, readyState: 0, sent: [], closed: null,
        addEventListener: (name, handler) => { handlers[name] = handler; },
        send: (data) => socket.sent.push(JSON.parse(data)),
        close: (code, reason) => {
          if (code !== 1000 && !(code >= 3000 && code <= 4999)) throw new DOMException("invalid code", "InvalidAccessError"); // as the real one
          socket.closed = [code, reason];
          socket.readyState = 3;
        },
        fire: (name, event = {}) => handlers[name]?.(event),
        open: () => { socket.readyState = 1; socket.fire("open"); },
        // hz's end of the exchange, for the token of the last attach unless another is given.
        prove: (known = token(), where = new URL(origin).host) => socket.say({ nonce: THEIRS, proof: bridgeProof(known, "hz", where, socket.sent[0].nonce, THEIRS) }),
        say: (value) => socket.fire("message", { data: typeof value === "string" ? value : JSON.stringify(value) }) };
      sockets.push(socket); return socket;
    },
    setTimer: (run, delay) => { const timer = { delay, run: () => { timers.splice(timers.indexOf(timer), 1); run(); } }; timers.push(timer); return timer; },
    clearTimer: (timer) => { if (timers.includes(timer)) timers.splice(timers.indexOf(timer), 1); },
  });
  attach();
  const settle = () => new Promise((resolve) => setImmediate(resolve));
  const ready = () => { bridge.start(); const socket = sockets.at(-1); socket.open(); socket.prove(); socket.say({ ready: true, version: 1 }); socket.sent.length = 0; return socket; };
  // The wait for hz's proof is a timer too; these are the ones that dial again.
  const redials = () => timers.filter((timer) => timer.delay !== PATIENCE_MS);
  return { bridge, sockets, timers, redials, handled, settle, ready, attach, token, emit: (event) => listener?.(event) };
}

test("the bridge proves that it knows the token of its attach and never sends it, nor the session token", () => {
  const f = fixture();
  f.bridge.start();
  f.bridge.start();
  assert.equal(f.sockets.length, 1);
  const [socket] = f.sockets;
  assert.equal(socket.url, `ws://127.0.0.1:8737${BRIDGE_PATH}`);
  assert.equal(socket.origin, "http://127.0.0.1:8737");
  assert.deepEqual(socket.sent, []);
  socket.open();
  const { nonce } = socket.sent[0];
  assert.deepEqual(socket.sent, [{ hello: "hz-browser-bridge", version: 1, place: "tabs", nonce }]);
  assert.match(nonce, /^[A-Za-z0-9_-]{43}$/);
  socket.prove();
  assert.deepEqual(socket.sent.slice(1), [{ proof: bridgeProof(f.token(), "app", "127.0.0.1:8737", nonce, THEIRS) }]);
  assert.equal(f.bridge.connected(), false);
  socket.say({ ready: true, version: 1 });
  assert.equal(f.bridge.connected(), true);
  for (const secret of [SESSION, f.token()]) assert(!JSON.stringify([socket.sent, socket.url]).includes(secret));
  assert.match(newBridgeToken(), /^[A-Za-z0-9_-]{43}$/);
  assert.equal(BRIDGE_TOKEN_ENV, "HEINZEL_UI_BROWSER_BRIDGE");
});

test("both ends make the same proof", () => {
  // The same values are in tests/unit/heads/web_browser_bridge_test.py.
  assert.equal(bridgeProof("t".repeat(43), "hz", "127.0.0.1:8737", "a".repeat(43), "b".repeat(43)),
    "d99e24745141e62b71e5d90f60518b302379bb2a9a74594c282b50a3afd0cae3");
});

test("whoever listens on hz's port gets nothing it could use, whatever it answers", async () => {
  const wrong = { nonce: THEIRS, proof: "0".repeat(64) };
  for (const first of [{ ready: true, version: 1 }, wrong, { ...wrong, proof: "" }, { ...wrong, proof: 1 }, { ...wrong, proof: "\u00e9".repeat(64) },
    { nonce: THEIRS },
    { id: "1", command: "tabs", agent: AGENT, args: {} }, [], "not json"]) {
    const f = fixture();
    f.bridge.start();
    const [socket] = f.sockets;
    socket.open();
    socket.say(first);
    await f.settle();
    assert.notEqual(socket.closed, null);
    assert.equal(socket.sent.length, 1, "the app says nothing after its random value");
    assert(!JSON.stringify(socket.sent).includes(f.token()));
    assert.deepEqual(f.handled, []);
    assert.equal(f.bridge.connected(), false);
  }
  // The frames of the real hz passed on from another port, or a proof for another token.
  for (const [known, where] of [[undefined, "127.0.0.1:9999"], ["x".repeat(43), undefined]]) {
    const f = fixture();
    f.bridge.start();
    f.sockets[0].open();
    f.sockets[0].prove(known, where);
    assert.notEqual(f.sockets[0].closed, null);
    assert.equal(f.sockets[0].sent.length, 1);
  }
});

test("a listener that says nothing holds the app only for a moment", () => {
  const f = fixture();
  f.bridge.start();
  f.sockets[0].open();
  const wait = f.timers.find((timer) => timer.delay === PATIENCE_MS);
  wait.run();
  assert.notEqual(f.sockets[0].closed, null);
  f.redials()[0].run();
  assert.equal(f.sockets.length, 2);
  const open = fixture();
  open.ready();
  assert.equal(open.timers.length, 0, "an open bridge waits for nothing");
});

test("each attach has a token of its own; one hz did not take changes nothing", () => {
  const f = fixture();
  const first = f.token();
  assert.notEqual(f.attach(), first);
  const used = f.token();
  const socket = f.ready();
  assert.equal(f.attach(), used, "while the bridge is open hz takes no other");
  socket.readyState = 3;
  socket.fire("close");
  const refused = f.attach(false);
  assert.notEqual(refused, used);
  f.redials()[0].run();
  f.sockets[1].open();
  f.sockets[1].prove(used);
  assert.equal(f.sockets[1].sent.length, 2, "the app goes on with the token hz knows");
});

test("each try hz doesn't know the app is told, an open bridge that ends is not; a new token is tried at once", () => {
  let told = 0;
  const f = fixture({ unknown: () => { told += 1; } });
  const socket = f.ready();
  socket.fire("close");
  assert.equal(told, 0, "hz restarts: the same token is tried first");
  f.redials()[0].run();
  f.sockets[1].open();
  f.sockets[1].fire("close");
  assert.equal(told, 1);
  f.redials()[0].run();
  f.sockets[2].fire("error");
  f.sockets[2].fire("close");
  assert.equal(told, 2);
  f.attach();
  assert.equal(f.sockets.length, 4, "it does not wait for the next try");
  assert.deepEqual(f.redials(), []);
  f.sockets[3].open(); f.sockets[3].prove(); f.sockets[3].say({ ready: true, version: 1 });
  assert.equal(f.bridge.connected(), true);
  f.bridge.stop();
  assert.equal(told, 2);
});

test("an app whose first token hz refused tells it at each try, and dials with none", () => {
  let told = 0;
  const bridge = createBrowserBridge({ connection: () => ({ origin: "http://127.0.0.1:8737" }), engine: {}, listen: () => () => {},
    open: () => assert.fail("no token, no dial"), setTimer: () => 1, clearTimer: () => {}, unknown: () => { told += 1; } });
  bridge.offer();
  bridge.registered(false);
  bridge.start();
  assert.equal(told, 1);
});

test("nothing runs before the daemon's exact ready answer", async () => {
  for (const second of [{ id: "1", command: "tabs", agent: AGENT, args: {} }, { ready: true }, { ready: true, version: 2 },
    { ready: "yes", version: 1 }, { ready: true, version: 1, extra: 1 }, [], "not json"]) {
    const f = fixture();
    f.bridge.start();
    const [socket] = f.sockets;
    socket.open();
    socket.prove();
    socket.say(second);
    await f.settle();
    assert.notEqual(socket.closed, null);
    assert.deepEqual(f.handled, []);
    assert.equal(f.bridge.connected(), false);
  }
});

test("a command is answered under its id; a refusal carries its code", async () => {
  const f = fixture({ handle: async ({ command }) => {
    if (command === "read") throw new BridgeError("paused", "The person took over this tab.");
    if (command === "text") throw new TypeError("internal detail");
    return { tabs: [] };
  } });
  const socket = f.ready();
  assert.equal(f.bridge.connected(), true);
  socket.say({ id: "a", command: "tabs", agent: AGENT, args: {} });
  socket.say({ id: "b", command: "read", agent: AGENT, args: { tab: "t-00000000" } });
  socket.say({ id: "c", command: "text", agent: AGENT, args: { tab: "t-00000000" } });
  await f.settle();
  assert.deepEqual(f.handled[0], { command: "tabs", agent: AGENT, args: {} });
  assert.deepEqual(socket.sent, [
    { id: "a", ok: true, result: { tabs: [] } },
    { id: "b", ok: false, error: { code: "paused", message: "The person took over this tab." } },
    { id: "c", ok: false, error: { code: "failed", message: "The browser could not do that." } },
  ]);
});

test("exact keys: a malformed command never reaches the engine", async () => {
  const f = fixture();
  const socket = f.ready();
  for (const message of [
    { id: "1", command: "tabs", agent: AGENT },
    { id: "2", command: "tabs", agent: AGENT, args: {}, window: 1 },
    { id: "3", command: "evaluate", agent: AGENT, args: {} },
    { id: "4", command: "tabs", agent: "chat-1", args: {} },
    { id: "5", command: "tabs", agent: AGENT, args: [] },
    { id: "6", command: "constructor", agent: AGENT, args: {} },
    { id: "7", command: 7, agent: AGENT, args: {} },
  ]) socket.say(message);
  await f.settle();
  assert.deepEqual(f.handled, []);
  assert.deepEqual(socket.sent.map((answer) => [answer.id, answer.ok, answer.error.code]), ["1", "2", "3", "4", "5", "6", "7"].map((id) => [id, false, "invalid"]));
  assert.equal(socket.closed, null);
  // Without an id, with a binary frame or with too much there is nothing to answer: the socket goes.
  for (const bad of [{ command: "tabs", agent: AGENT, args: {} }, { id: "x".repeat(65), command: "tabs", agent: AGENT, args: {} }]) {
    const next = fixture();
    const target = next.ready();
    target.say(bad);
    assert.notEqual(target.closed, null);
    assert.deepEqual(next.handled, []);
  }
  const big = fixture();
  const target = big.ready();
  target.say(JSON.stringify({ id: "1", command: "tabs", agent: AGENT, args: { pad: "x".repeat(2 * 1024 * 1024) } }));
  target.fire("message", { data: new ArrayBuffer(4) });
  assert.equal(target.closed[0], 4009);
  assert.deepEqual(big.handled, []);
});

test("tab events go to the daemon only while the bridge is ready", () => {
  const f = fixture();
  f.bridge.start();
  const [socket] = f.sockets;
  socket.open();
  socket.prove();
  f.emit({ event: "stop", agent: "chat-1", tab: null });
  assert.equal(socket.sent.length, 2);
  socket.say({ ready: true, version: 1 });
  f.emit({ event: "take-over", agent: "chat-1", tab: "t-00000001" });
  assert.deepEqual(socket.sent.at(-1), { event: "take-over", agent: "chat-1", tab: "t-00000001" });
});

test("a lost socket is dialled again with a growing wait; stop ends it", async () => {
  const f = fixture();
  const socket = f.ready();
  socket.readyState = 3;
  socket.fire("close");
  assert.equal(f.bridge.connected(), false);
  assert.deepEqual(f.redials().map((timer) => timer.delay), [1000]);
  f.redials()[0].run();
  assert.equal(f.sockets.length, 2);
  // A refused dial: error and close both arrive, one retry is planned, and the wait doubles.
  f.sockets[1].fire("error");
  f.sockets[1].fire("close");
  assert.deepEqual(f.redials().map((timer) => timer.delay), [2000]);
  f.redials()[0].run();
  // An answer of a call that outlived its socket goes nowhere.
  let finish;
  const slow = fixture({ handle: () => new Promise((resolve) => { finish = resolve; }) });
  const old = slow.ready();
  old.say({ id: "1", command: "tabs", agent: AGENT, args: {} });
  old.readyState = 3;
  old.fire("close");
  slow.redials()[0].run();
  const fresh = slow.sockets[1];
  fresh.open(); fresh.prove(); fresh.say({ ready: true, version: 1 });
  finish({});
  await slow.settle();
  assert.deepEqual(old.sent, []);
  assert.equal(fresh.sent.length, 2, "only its own hello and proof");
  // Stop closes the socket, forgets the retry and the listener.
  f.sockets[2].open();
  f.bridge.stop();
  assert.deepEqual(f.sockets[2].closed, [1000, "Closing."]);
  f.sockets[2].fire("close");
  assert.deepEqual(f.timers, []);
  f.emit({ event: "stop", agent: "chat-1", tab: null });
  assert.equal(f.sockets.length, 3);
});

test("without a local service there is no dial, only a later try", () => {
  let current = null;
  const f = fixture({ connection: () => current });
  f.bridge.start();
  assert.equal(f.sockets.length, 0);
  current = { origin: "http://127.0.0.1:9000", token: SESSION };
  f.redials()[0].run();
  assert.equal(f.sockets[0].url, "ws://127.0.0.1:9000/api/browser-bridge");
});
