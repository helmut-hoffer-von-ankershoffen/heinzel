// The relay's contract (ADR 0176): only signed, fresh requests of the install that owns a route are accepted; limits
// hold; nothing but routing is stored; APNs sees only the placeholder and the ciphertext; 410 drops the route.
import assert from "node:assert/strict";
import { test } from "node:test";
import { b64url, handle, installId, LIMITS, MAX_BODY, PLACEHOLDER, signedText } from "../src/relay.js";

class MemoryStore {
  constructor() {
    this.values = new Map();
  }
  async get(key) {
    return this.values.get(key) ?? null;
  }
  async put(key, value) {
    this.values.set(key, value);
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

async function signed(who, method, path, value, { timestamp = 1_000_000, id = who.id } = {}) {
  const body = value === undefined ? new Uint8Array() : new TextEncoder().encode(JSON.stringify(value));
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
  assert.equal(deps.store.values.size, 1); // only the enrolment counter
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
  assert.ok(added.every((key) => key.startsWith("limit:")), added.join());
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
