// The relay's contract (ADR 0176): only signed, fresh requests of the install that owns a route are accepted; limits
// hold; nothing but routing is stored; APNs sees only the placeholder and the ciphertext; 410 drops the route.
import assert from "node:assert/strict";
import { test } from "node:test";
import { b64url, handle, installId, LIMITS, MAX_BODY, MAX_ROUTES, PLACEHOLDER, ROUTE_TTL, signedText, WIDGET_TOPIC } from "../src/relay.js";

class MemoryStore {
  constructor() {
    this.values = new Map();
    this.ttl = new Map();
  }
  async get(key) {
    return this.values.get(key) ?? null;
  }
  async put(key, value, options = {}) {
    this.values.set(key, value);
    this.ttl.set(key, options.expirationTtl);
  }
  async delete(key) {
    this.values.delete(key);
  }
}

async function install() {
  const pair = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
  const raw = new Uint8Array(await crypto.subtle.exportKey("raw", pair.publicKey));
  return { pair, raw, id: await installId(raw) };
}

// hz puts a fresh nonce into every body, so two identical intents are two distinct signed requests.
async function signed(who, method, path, value, { timestamp = 1_000_000, id = who.id, nonce = crypto.randomUUID() } = {}) {
  const body = new TextEncoder().encode(JSON.stringify({ ...(value ?? {}), nonce }));
  const text = await signedText(method, path, String(timestamp), body);
  const signature = new Uint8Array(await crypto.subtle.sign({ name: "Ed25519" }, who.pair.privateKey, text));
  return new Request(`https://push.example.test${path}`, {
    method,
    body: method === "GET" ? undefined : body,
    headers: { "heinzel-install": id, "heinzel-timestamp": String(timestamp), "heinzel-signature": b64url(signature) },
  });
}

function relay() {
  const sent = [];
  const deps = {
    store: new MemoryStore(),
    now: () => 1_000_000,
    client: "198.51.100.7",
    topic: "team.example.app",
    apnsAnswer: { status: 200 },
    apns: async (request) => {
      sent.push(request);
      return deps.apnsAnswer;
    },
  };
  return { deps, sent };
}

const ROUTE = "route-0123456789abcdef";
const TOKEN = "ab".repeat(32);
const route = (who) => signed(who, "PUT", `/v1/routes/${ROUTE}`, { token: TOKEN, environment: "production", topic: "team.example.app" });
const push = (who, extra = {}) =>
  signed(who, "POST", "/v1/push", { route: ROUTE, ciphertext: "Y2lwaGVy", collapse: "collapse-12345678", kind: "alert", ...extra });

async function enrolled(deps) {
  const who = await install();
  const answer = await handle(await signed(who, "POST", "/v1/installs", { public_key: b64url(who.raw) }), deps);
  assert.equal(answer.status, 200);
  assert.deepEqual(await answer.json(), { install: who.id });
  return who;
}

test("an install enrols with its own key and the id is the key's digest", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  assert.equal(deps.store.values.get(`install:${who.id}`), b64url(who.raw));
});

test("enrolment needs a signature by the key it enrols", async () => {
  const { deps } = relay();
  const who = await install();
  const other = await install();
  const forged = await signed(other, "POST", "/v1/installs", { public_key: b64url(who.raw) }, { id: who.id });
  assert.equal((await handle(forged, deps)).status, 401);
  assert.equal([...deps.store.values.keys()].filter((key) => !key.startsWith("limit:")).length, 0);
});

test("an unsigned, stale or unknown request is refused", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  const unsigned = new Request(`https://push.example.test/v1/routes/${ROUTE}`, { method: "PUT", body: "{}" });
  assert.equal((await handle(unsigned, deps)).status, 401);
  const stale = await signed(who, "PUT", `/v1/routes/${ROUTE}`, {}, { timestamp: 1_000_000 - 301 });
  assert.equal((await handle(stale, deps)).status, 401);
  const stranger = await install();
  assert.equal((await handle(await route(stranger), deps)).status, 401);
});

test("a signature binds the body: a changed token is refused", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  const good = await route(who);
  const tampered = new Request(good.url, {
    method: "PUT",
    headers: good.headers,
    body: JSON.stringify({ token: "cd".repeat(32), environment: "production", topic: "team.example.app" }),
  });
  assert.equal((await handle(tampered, deps)).status, 401);
});

test("a route stores only install, token, environment and topic, and another install can't use it", async () => {
  const { deps, sent } = relay();
  const who = await enrolled(deps);
  assert.equal((await handle(await route(who), deps)).status, 200);
  assert.deepEqual(JSON.parse(deps.store.values.get(`route:${ROUTE}`)), {
    install: who.id,
    token: TOKEN,
    environment: "production",
    topic: "team.example.app",
  });
  const other = await enrolled(deps);
  assert.equal((await handle(await route(other), deps)).status, 404);
  assert.equal((await handle(await push(other), deps)).status, 404);
  assert.equal((await handle(await signed(other, "DELETE", `/v1/routes/${ROUTE}`), deps)).status, 404);
  assert.equal(sent.length, 0);
});

test("a push reaches APNs as the placeholder and the ciphertext, and nothing of it is stored", async () => {
  const { deps, sent } = relay();
  const who = await enrolled(deps);
  await handle(await route(who), deps);
  const before = new Set(deps.store.values.keys());
  const answer = await handle(await push(who), deps);
  assert.equal(answer.status, 200);
  assert.equal(sent.length, 1);
  assert.deepEqual(sent[0].payload, { aps: { alert: PLACEHOLDER, "mutable-content": 1 }, e: "Y2lwaGVy" });
  assert.equal(sent[0].headers["apns-push-type"], "alert");
  assert.equal(sent[0].headers["apns-collapse-id"], "collapse-12345678");
  assert.equal(sent[0].environment, "production");
  const added = [...deps.store.values.keys()].filter((key) => !before.has(key));
  assert.ok(added.every((key) => key.startsWith("limit:") || key.startsWith("seen:")), added.join());
  assert.ok(![...deps.store.values.values()].some((value) => value.includes("Y2lwaGVy")));
});

test("a background push carries no alert", async () => {
  const { deps, sent } = relay();
  const who = await enrolled(deps);
  await handle(await route(who), deps);
  await handle(await push(who, { kind: "background" }), deps);
  assert.deepEqual(sent[0].payload.aps, { "content-available": 1 });
  assert.equal(sent[0].headers["apns-push-type"], "background");
  assert.equal(sent[0].headers["apns-priority"], "5");
});

test("APNs 410 deletes the route and tells the install", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  await handle(await route(who), deps);
  deps.apnsAnswer = { status: 410, reason: "Unregistered" };
  assert.equal((await handle(await push(who), deps)).status, 410);
  assert.equal(deps.store.values.has(`route:${ROUTE}`), false);
});

test("an install unregisters its route", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  await handle(await route(who), deps);
  const answer = await handle(await signed(who, "DELETE", `/v1/routes/${ROUTE}`), deps);
  assert.deepEqual(await answer.json(), { deleted: true });
  assert.equal(deps.store.values.has(`route:${ROUTE}`), false);
});

test("pushes per route are limited", async () => {
  const { deps, sent } = relay();
  const who = await enrolled(deps);
  await handle(await route(who), deps);
  for (let index = 0; index < LIMITS.route.max; index++) assert.equal((await handle(await push(who), deps)).status, 200);
  const over = await handle(await push(who), deps);
  assert.equal(over.status, 429);
  assert.equal(over.headers.get("retry-after"), "3600");
  assert.equal(sent.length, LIMITS.route.max);
});

test("enrolments per address are limited", async () => {
  const { deps } = relay();
  for (let index = 0; index < LIMITS.enrol.max; index++) await enrolled(deps);
  const who = await install();
  const answer = await handle(await signed(who, "POST", "/v1/installs", { public_key: b64url(who.raw) }), deps);
  assert.equal(answer.status, 429);
});

test("an oversized body or ciphertext is refused before anything is sent", async () => {
  const { deps, sent } = relay();
  const who = await enrolled(deps);
  await handle(await route(who), deps);
  assert.equal((await handle(await push(who, { ciphertext: "A".repeat(MAX_BODY) }), deps)).status, 413);
  assert.equal((await handle(await push(who, { ciphertext: "A".repeat(3601) }), deps)).status, 400);
  assert.equal((await handle(await push(who, { ciphertext: "not base64!" }), deps)).status, 400);
  assert.equal(sent.length, 0);
});

test("the relay's sources never log", async () => {
  const { readFile, readdir } = await import("node:fs/promises");
  const directory = new URL("../src/", import.meta.url);
  for (const name of await readdir(directory)) {
    const source = await readFile(new URL(name, directory), "utf8");
    assert.doesNotMatch(source, /console\.|\.log\(/, name);
  }
});

test("the key is Production-only and topic-specific: a sandbox or foreign-topic route is refused", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  const sandbox = await signed(who, "PUT", `/v1/routes/${ROUTE}`, { token: TOKEN, environment: "sandbox", topic: "team.example.app" });
  const answer = await handle(sandbox, deps);
  assert.equal(answer.status, 400);
  assert.match((await answer.json()).error, /production/);
  const foreign = await signed(who, "PUT", `/v1/routes/${ROUTE}`, { token: TOKEN, environment: "production", topic: "team.other.app" });
  assert.equal((await handle(foreign, deps)).status, 400);
  assert.equal(deps.store.values.has(`route:${ROUTE}`), false);
});

test("without a configured topic no route is accepted", async () => {
  const { deps } = relay();
  deps.topic = undefined;
  const who = await enrolled(deps);
  assert.equal((await handle(await route(who), deps)).status, 503);
});

test("a malformed signature of any length is refused, never thrown", async () => {
  const { deps } = relay();
  const who = await install();
  for (const signature of ["", "A", "AB", "ABC", "A".repeat(10), "A".repeat(85), "A".repeat(87), "A".repeat(200), "@@@@"]) {
    const request = await signed(who, "POST", "/v1/installs", { public_key: b64url(who.raw) });
    const headers = new Headers(request.headers);
    headers.set("heinzel-signature", signature);
    const answer = await handle(new Request(request.url, { method: "POST", headers, body: await request.arrayBuffer() }), deps);
    assert.equal(answer.status, 401, `signature ${JSON.stringify(signature)}`);
  }
});

test("anything unexpected answers 500 without detail", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  deps.store.get = async () => {
    throw new Error("disk on fire at /secret/path");
  };
  const answer = await handle(await route(who), deps);
  assert.equal(answer.status, 500);
  assert.deepEqual(await answer.json(), { error: "internal error" });
});

test("an APNs transport error is a 502, not a crash", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  await handle(await route(who), deps);
  deps.apns = async () => {
    throw new Error("GOAWAY");
  };
  assert.equal((await handle(await push(who), deps)).status, 502);
});

test("a replayed request is refused and sends nothing twice", async () => {
  const { deps, sent } = relay();
  const who = await enrolled(deps);
  await handle(await route(who), deps);
  const first = await push(who);
  const again = first.clone();
  assert.equal((await handle(first, deps)).status, 200);
  assert.equal((await handle(again, deps)).status, 409);
  assert.equal(sent.length, 1);
});

test("an install keeps at most MAX_ROUTES routes; updates and deletes still work", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  const put = (id) => signed(who, "PUT", `/v1/routes/${id}`, { token: TOKEN, environment: "production", topic: "team.example.app" });
  const ids = Array.from({ length: MAX_ROUTES }, (_, index) => `route-${String(index).padStart(16, "0")}`);
  for (const id of ids) assert.equal((await handle(await put(id), deps)).status, 200);
  assert.equal((await handle(await put("route-overflow-000000"), deps)).status, 409);
  assert.equal((await handle(await put(ids[0]), deps)).status, 200, "rotating a kept route is no new route");
  assert.equal((await handle(await signed(who, "DELETE", `/v1/routes/${ids[0]}`), deps)).status, 200);
  assert.equal((await handle(await put("route-overflow-000000"), deps)).status, 200);
});

test("a route expires unless registered again, and an expired one frees its place", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  await handle(await route(who), deps);
  assert.equal(deps.store.ttl.get(`route:${ROUTE}`), ROUTE_TTL);
  const put = (id) => signed(who, "PUT", `/v1/routes/${id}`, { token: TOKEN, environment: "production", topic: "team.example.app" });
  for (let index = 1; index < MAX_ROUTES; index++) await handle(await put(`route-${String(index).padStart(16, "0")}`), deps);
  deps.store.values.delete(`route:${ROUTE}`); // what KV does when the TTL passes
  assert.equal((await handle(await put("route-after-expiry-0"), deps)).status, 200);
});

test("route writes are rate-limited per install", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  for (let index = 0; index < LIMITS.routeWrites.max; index++) assert.equal((await handle(await route(who), deps)).status, 200);
  const over = await handle(await route(who), deps);
  assert.equal(over.status, 429);
});

test("the device's key hint reaches APNs, nothing else of the push", async () => {
  const { deps, sent } = relay();
  const who = await enrolled(deps);
  await handle(await route(who), deps);
  assert.equal((await handle(await push(who, { hint: "hint-1234567" }), deps)).status, 200);
  assert.equal(sent[0].payload.k, "hint-1234567");
  assert.equal((await handle(await push(who, { hint: "bad hint!" }), deps)).status, 400);
});

const ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";

test("a replay with the signature re-encoded (its last character's unused bits) is refused", async () => {
  const { deps, sent } = relay();
  const who = await enrolled(deps);
  await handle(await route(who), deps);
  const first = await push(who);
  const body = await first.clone().arrayBuffer();
  const signature = first.headers.get("heinzel-signature");
  assert.equal((await handle(first, deps)).status, 200);
  const last = ALPHABET.indexOf(signature.at(-1));
  for (const flip of [1, 2, 4, 8]) {
    const other = signature.slice(0, -1) + ALPHABET[last ^ flip];
    const headers = new Headers(first.headers);
    headers.set("heinzel-signature", other);
    const replay = await handle(new Request(first.url, { method: "POST", headers, body }), deps);
    assert.ok([401, 409].includes(replay.status), `flip ${flip}: ${replay.status}`);
  }
  assert.equal(sent.length, 1);
});

test("requests per install are limited before anything is remembered for them", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  let limited = 0;
  for (let index = 0; index < LIMITS.requests.max + 5; index++) {
    const answer = await handle(await signed(who, "POST", "/v1/nowhere", {}), deps);
    if (answer.status === 429) limited++;
  }
  assert.equal(limited, 6, "the enrolment was the install's first request");
  const seen = [...deps.store.values.keys()].filter((key) => key.startsWith("seen:"));
  assert.equal(seen.length, LIMITS.requests.max, "a limited request leaves nothing behind");
});

// Widgets: a second route of a device, one fixed push, off unless the platform says so, and never at the notices' cost.
const WIDGETS = "widgets-0123456789abcdef";
const widgetRoute = (who, id = WIDGETS) =>
  signed(who, "PUT", `/v1/routes/${id}`, { token: "cd".repeat(32), environment: "production", topic: `team.example.app${WIDGET_TOPIC}` });
const look = (who, extra = {}) => signed(who, "POST", "/v1/widget-pushes", { route: WIDGETS, ...extra });

async function withWidgets() {
  const { deps, sent } = relay();
  deps.widgets = true;
  const who = await enrolled(deps);
  assert.equal((await handle(await route(who), deps)).status, 200);
  assert.equal((await handle(await widgetRoute(who), deps)).status, 200);
  return { deps, sent, who };
}

test("without the switch a widget's route and its push are refused, as before there were any", async () => {
  for (const widgets of [undefined, false, "1", 1]) {
    const { deps, sent } = relay();
    deps.widgets = widgets;
    const who = await enrolled(deps);
    assert.equal((await handle(await widgetRoute(who), deps)).status, 400);
    assert.equal((await handle(await look(who), deps)).status, 404);
    assert.equal(sent.length, 0);
  }
});

test("switched off again, a route kept from before gets nothing", async () => {
  const { deps, sent, who } = await withWidgets();
  deps.widgets = false;
  assert.equal((await handle(await look(who), deps)).status, 404);
  assert.equal((await handle(await push(who, { route: WIDGETS }), deps)).status, 404);
  assert.equal(sent.length, 0);
});

test("a widget's push is one fixed body, and the install can add nothing to it", async () => {
  const { deps, sent, who } = await withWidgets();
  for (const extra of [{ ciphertext: "Y2lwaGVy" }, { card: "x" }, { kind: "alert" }, { collapse: "collapse-12345678" }])
    assert.equal((await handle(await look(who, extra), deps)).status, 400);
  assert.equal(sent.length, 0);
  assert.equal((await handle(await look(who), deps)).status, 200);
  assert.deepEqual(sent, [
    {
      token: "cd".repeat(32),
      environment: "production",
      headers: {
        "apns-topic": "team.example.app.push-type.widgets",
        "apns-push-type": "widgets",
        "apns-priority": "5",
        "apns-expiration": "1003600",
      },
      payload: { aps: { "content-changed": true } },
    },
  ]);
});

test("each kind of push goes only to its own kind of route, and only for the install that owns it", async () => {
  const { deps, sent, who } = await withWidgets();
  assert.equal((await handle(await push(who, { route: WIDGETS }), deps)).status, 404);
  assert.equal((await handle(await look(who, { route: ROUTE }), deps)).status, 404);
  const other = await enrolled(deps);
  assert.equal((await handle(await look(other), deps)).status, 404);
  assert.equal(sent.length, 0);
});

test("only the app's own widget topic is taken, not another app's or one that merely ends like it", async () => {
  const { deps } = relay();
  deps.widgets = true;
  const who = await enrolled(deps);
  for (const topic of [`team.other.app${WIDGET_TOPIC}`, `x.team.example.app${WIDGET_TOPIC}`, "team.example.app.push-type.liveactivity"]) {
    const put = await signed(who, "PUT", `/v1/routes/${WIDGETS}`, { token: TOKEN, environment: "production", topic });
    assert.equal((await handle(put, deps)).status, 400);
  }
});

test("a device's widgets get at most one push a minute and a hundred a day", async () => {
  const { deps, sent, who } = await withWidgets();
  let now = 86400 * 20;
  deps.now = () => now;
  const ask = async () => handle(await signed(who, "POST", "/v1/widget-pushes", { route: WIDGETS }, { timestamp: now }), deps);
  assert.equal((await ask()).status, 200);
  const second = await ask();
  assert.equal(second.status, 429);
  assert.equal(second.headers.get("retry-after"), "60");
  for (let n = 1; n < LIMITS.widgetDay.max; n++) {
    now += 60;
    assert.equal((await ask()).status, 200);
  }
  now += 60;
  assert.equal((await ask()).status, 429);
  assert.equal(sent.length, LIMITS.widgetDay.max);
});

test("widgets that ask without end take nothing from the notices", async () => {
  const { deps, who } = await withWidgets();
  const before = new Map([...deps.store.values].filter(([key]) => key.startsWith("limit:")));
  for (let n = 0; n < LIMITS.widgetRequests.max + 5; n++) await handle(await look(who), deps);
  assert.equal((await handle(await look(who), deps)).status, 429);
  for (const [key, used] of before) assert.equal(deps.store.values.get(key), used, key);
  assert.equal((await handle(await push(who), deps)).status, 200);
});

test("all installs together stay under one daily number", async () => {
  const { deps, sent, who } = await withWidgets();
  deps.store.values.set(`limit:widget-all:86400:${Math.floor(1_000_000 / 86400)}`, String(LIMITS.widgetAllDay.max));
  const before = new Map(deps.store.values);
  assert.equal((await handle(await look(who), deps)).status, 429);
  assert.deepEqual(deps.store.values, before, "a refusal then writes nothing at all");
  assert.equal(sent.length, 0);
  assert.equal((await handle(await push(who), deps)).status, 200);
});

test("a widget token Apple no longer knows loses its route, and the notices' route stays", async () => {
  const { deps, who } = await withWidgets();
  deps.apnsAnswer = { status: 410, reason: "Unregistered" };
  assert.equal((await handle(await look(who), deps)).status, 410);
  assert.equal(deps.store.values.has(`route:${WIDGETS}`), false);
  assert.equal(deps.store.values.has(`route:${ROUTE}`), true);
});

test("a widget route and a notice route never turn into each other, so neither cap can be passed", async () => {
  const { deps, who } = await withWidgets();
  const id = (n) => `turning-${String(n).padStart(16, "0")}`;
  const notice = (n) => signed(who, "PUT", `/v1/routes/${id(n)}`, { token: TOKEN, environment: "production", topic: "team.example.app" });
  for (let n = 0; n < MAX_ROUTES - 1; n++) {
    assert.equal((await handle(await widgetRoute(who, id(n)), deps)).status, 200);
    assert.equal((await handle(await notice(n), deps)).status, 409);
  }
  assert.equal((await handle(await widgetRoute(who, ROUTE), deps)).status, 409);
  const topics = [...deps.store.values].filter(([key]) => key.startsWith("route:")).map(([, value]) => JSON.parse(value).topic);
  assert.equal(topics.filter((topic) => topic === "team.example.app").length, 1);
  assert.equal((await handle(await signed(who, "DELETE", `/v1/routes/${id(0)}`), deps)).status, 200);
  assert.equal((await handle(await notice(0), deps)).status, 200, "deleted first, it may");
});

test("a notice route still takes the relay's new topic, as it always did", async () => {
  const { deps } = relay();
  const who = await enrolled(deps);
  assert.equal((await handle(await route(who), deps)).status, 200);
  deps.topic = "team.example.next";
  const put = signed(who, "PUT", `/v1/routes/${ROUTE}`, { token: TOKEN, environment: "production", topic: deps.topic });
  assert.equal((await handle(await put, deps)).status, 200);
});

test("installs with made-up tokens can't use up the day of a real device", async () => {
  const { deps, who } = await withWidgets();
  let now = 86400 * 20;
  deps.now = () => now;
  const at = { get timestamp() { return now; } };
  const put = (from, id, token) =>
    signed(from, "PUT", `/v1/routes/${id}`, { token, environment: "production", topic: `team.example.app${WIDGET_TOPIC}` }, at);
  const ask = async (from, id) => (await handle(await signed(from, "POST", "/v1/widget-pushes", { route: id }, at), deps)).status;
  const real = async (id) => {
    deps.apnsAnswer = { status: 200 };
    const status = await ask(who, id);
    deps.apnsAnswer = { status: 400, reason: "BadDeviceToken" };
    return status;
  };
  assert.equal(await real(WIDGETS), 200, "Apple took one of its pushes");
  let reached = 0;
  for (let n = 0; n < 4; n++) {
    const stranger = await install();
    await handle(await signed(stranger, "POST", "/v1/installs", { public_key: b64url(stranger.raw) }, at), deps);
    for (let m = 0; m < 40; m++) {
      const id = `stranger-${n}-${String(m).padStart(16, "0")}`;
      now += 90;
      await handle(await put(stranger, id, "ef".repeat(32)), deps);
      const status = await ask(stranger, id);
      assert.ok([410, 429, 404].includes(status), String(status)); // 404: past its cap of routes
      if (status === 410) reached += 1;
    }
  }
  assert.equal(reached, 4 * LIMITS.widgetNewDay.max);
  assert.equal(await real(WIDGETS), 200);
  assert.equal(deps.store.values.has(`limit:widget-all:86400:${Math.floor(now / 86400)}`), true);
  assert.equal(deps.store.values.get(`limit:widget-all:86400:${Math.floor(now / 86400)}`), "1", "only the known install counts there");
});

test("many new installs share a small number of their own", async () => {
  const { deps, sent, who } = await withWidgets();
  const day = Math.floor(1_000_000 / 86400);
  deps.store.values.set(`limit:widget-new-all:86400:${day}`, String(LIMITS.widgetNewAllDay.max));
  assert.equal((await handle(await look(who), deps)).status, 429);
  deps.store.values.set(`widget-known:${who.id}`, "1");
  assert.equal((await handle(await look(who), deps)).status, 200);
  assert.equal(sent.length, 1);
});

test("an install in use stays a known one, with one writing a week", async () => {
  const { deps, who } = await withWidgets();
  const start = 20 * 86400;
  let now = start;
  deps.now = () => now;
  const key = `widget-known:${who.id}`;
  const written = [];
  const put = deps.store.put.bind(deps.store);
  deps.store.put = async (name, value, options) => {
    if (name === key) written.push([value, options.expirationTtl]);
    return put(name, value, options);
  };
  for (let day = 0; day < 15; day++) {
    now = start + day * 86400;
    const asked = await signed(who, "POST", "/v1/widget-pushes", { route: WIDGETS }, { timestamp: now });
    assert.equal((await handle(asked, deps)).status, 200, `day ${day}`);
  }
  assert.deepEqual(written, ["20", "27", "34"].map((day) => [day, 60 * 86400]));
});

test("widget routes have a cap of their own", async () => {
  const { deps } = relay();
  deps.widgets = true;
  const who = await enrolled(deps);
  const id = (n) => `widgets-${String(n).padStart(16, "0")}`;
  for (let n = 0; n < MAX_ROUTES; n++) assert.equal((await handle(await widgetRoute(who, id(n)), deps)).status, 200);
  assert.equal((await handle(await widgetRoute(who, id(MAX_ROUTES)), deps)).status, 409);
  assert.equal((await handle(await route(who), deps)).status, 200);
});
