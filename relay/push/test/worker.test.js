// The Worker variant (ADR 0176): one SQLite-backed Durable Object holds all state, so limits and the replay check are
// exact even for requests that arrive at once; the Worker caps the body while streaming and names the caller.
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import { b64url, clientScope, handle, installId, LIMITS, MAX_BODY, readBody, signedText } from "../src/relay.js";
import { SqlStore } from "../src/store.js";
import { CLIENT_HEADER, Relay } from "../src/object.js";
import * as main from "../src/worker.js";

const worker = main.default;

/** `ctx.storage` of a SQLite-backed Durable Object, on Node's own SQLite: `sql.exec(...)` returns a cursor. */
function storage() {
  const db = new DatabaseSync(":memory:");
  let alarm = null;
  return {
    sql: {
      exec: (query, ...bindings) => {
        const rows = db.prepare(query).all(...bindings); // run at once, as the Durable Object's exec does
        return { toArray: () => rows };
      },
    },
    getAlarm: async () => alarm,
    setAlarm: async (at) => {
      alarm = at;
    },
  };
}

function object(now = () => 1_000_000) {
  const ctx = { storage: storage() };
  return new Relay(ctx, { APNS_TOPIC: "team.example.app" }, now);
}

async function install() {
  const pair = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
  const raw = new Uint8Array(await crypto.subtle.exportKey("raw", pair.publicKey));
  return { pair, raw, id: await installId(raw) };
}

async function signed(who, method, path, value, headers = {}) {
  const body = new TextEncoder().encode(JSON.stringify({ ...(value ?? {}), nonce: crypto.randomUUID() }));
  const text = await signedText(method, path, "1000000", body);
  const signature = new Uint8Array(await crypto.subtle.sign({ name: "Ed25519" }, who.pair.privateKey, text));
  return new Request(`https://push.example.test${path}`, {
    method,
    body,
    headers: { "heinzel-install": who.id, "heinzel-timestamp": "1000000", "heinzel-signature": b64url(signature), ...headers },
  });
}

const enrolment = (who, client) =>
  signed(who, "POST", "/v1/installs", { public_key: b64url(who.raw) }, client ? { [CLIENT_HEADER]: client } : {});

test("the SQLite store keeps values until they expire and prunes them", async () => {
  let now = 100;
  const store = new SqlStore(storage().sql, () => now);
  await store.put("route:a", "x");
  await store.put("limit:a", "1", { expirationTtl: 60 });
  await store.put("limit:a", "2", { expirationTtl: 60 });
  assert.equal(await store.get("limit:a"), "2");
  now = 160;
  assert.equal(await store.get("limit:a"), null);
  assert.equal(store.prune(), 1);
  await store.delete("route:a");
  assert.equal(await store.get("route:a"), null);
  assert.equal(store.prune(), 0);
});

test("a store call never yields to another request: a count's get and put run back to back", async () => {
  const store = new SqlStore(storage().sql, () => 100);
  let other = false;
  setImmediate(() => (other = true));
  setTimeout(() => (other = true), 0);
  const used = Number((await store.get("limit:x")) ?? "0");
  await store.put("limit:x", String(used + 1), { expirationTtl: 60 });
  await store.get("seen:x");
  await store.delete("seen:x");
  assert.equal(other, false, "another event ran between a store's get and put");
});

test("concurrent requests are counted exactly: no more than the per-install limit passes", async () => {
  const relay = object();
  const who = await install();
  assert.equal((await relay.fetch(await enrolment(who))).status, 200);
  const requests = await Promise.all(
    Array.from({ length: LIMITS.requests.max + 10 }, () => signed(who, "POST", "/v1/nothing", {})),
  );
  const answers = await Promise.all(requests.map((request) => relay.fetch(request)));
  const statuses = answers.map((answer) => answer.status);
  // The enrolment used one of the window's requests.
  assert.equal(statuses.filter((status) => status === 404).length, LIMITS.requests.max - 1);
  assert.equal(statuses.filter((status) => status === 429).length, 11);
});

test("one signature sent many times at once is accepted exactly once", async () => {
  const relay = object();
  const who = await install();
  assert.equal((await relay.fetch(await enrolment(who))).status, 200);
  const original = await signed(who, "POST", "/v1/nothing", {});
  const body = await original.arrayBuffer();
  const copies = Array.from({ length: 8 }, () => new Request(original.url, { method: "POST", headers: original.headers, body }));
  const statuses = (await Promise.all(copies.map((request) => relay.fetch(request)))).map((answer) => answer.status);
  assert.equal(statuses.filter((status) => status === 404).length, 1);
  assert.equal(statuses.filter((status) => status === 409).length, 7);
});

test("enrolments count by IPv6 /64: other addresses in the same /64 share the limit", async () => {
  const relay = object();
  for (let index = 0; index < LIMITS.enrol.max; index++)
    assert.equal((await relay.fetch(await enrolment(await install(), `2001:db8:1:2::${index.toString(16)}`))).status, 200);
  assert.equal((await relay.fetch(await enrolment(await install(), "2001:db8:1:2:ffff:1:2:3"))).status, 429);
  assert.equal((await relay.fetch(await enrolment(await install(), "2001:db8:1:3::1"))).status, 200);
});

test("an address scope is the IPv4 address or the IPv6 /64", () => {
  assert.equal(clientScope("198.51.100.7"), "198.51.100.7");
  assert.equal(clientScope("::ffff:198.51.100.7"), "198.51.100.7");
  assert.equal(clientScope("2001:DB8:0:0012:1::1"), "2001:db8:0:12::/64");
  assert.equal(clientScope("2001:db8::"), "2001:db8:0:0::/64");
  assert.equal(clientScope("fe80::1%en0"), "fe80:0:0:0::/64");
  assert.equal(clientScope("2001:db8:1:2:3:4:5:6"), "2001:db8:1:2::/64");
  assert.equal(clientScope(undefined), "unknown");
  assert.equal(clientScope("not:an::address::"), "not:an::address::");
});

test("the body cap holds while streaming: an unannounced large body is cancelled, never read whole", async () => {
  let pulled = 0;
  let cancelled = false;
  const stream = new ReadableStream({
    pull(controller) {
      pulled += 1024;
      controller.enqueue(new Uint8Array(1024));
      if (pulled > 1_000_000) controller.close();
    },
    cancel() {
      cancelled = true;
    },
  });
  const request = new Request("https://push.example.test/v1/push", { method: "POST", body: stream, duplex: "half" });
  assert.equal(await readBody(request), null);
  assert.ok(cancelled);
  assert.ok(pulled <= MAX_BODY + 2048, `read ${pulled} bytes`);
  const exact = new Request("https://push.example.test/v1/push", { method: "POST", body: new Uint8Array(MAX_BODY) });
  assert.equal((await readBody(exact)).byteLength, MAX_BODY);
  const declared = new Request("https://push.example.test/v1/push", {
    method: "POST",
    body: "{}",
    headers: { "content-length": String(MAX_BODY + 1) },
  });
  assert.equal(await readBody(declared), null);
});

test("the Worker caps the body, names the caller from cf-connecting-ip and hands the rest to the one object", async () => {
  const forwarded = [];
  const names = [];
  const env = {
    RELAY: {
      idFromName: (name) => (names.push(name), name),
      get: () => ({
        fetch: async (request) => {
          forwarded.push({ client: request.headers.get(CLIENT_HEADER), body: await request.text() });
          return new Response("{}", { status: 200 });
        },
      }),
    },
  };
  const big = new Request("https://push.example.test/v1/push", { method: "POST", body: "A".repeat(MAX_BODY + 1) });
  assert.equal((await worker.fetch(big, env)).status, 413);
  assert.equal(forwarded.length, 0);
  const spoofed = new Request("https://push.example.test/v1/push", {
    method: "POST",
    body: "{}",
    headers: { "cf-connecting-ip": "2001:db8::7", [CLIENT_HEADER]: "192.0.2.1" },
  });
  assert.equal((await worker.fetch(spoofed, env)).status, 200);
  assert.deepEqual(forwarded, [{ client: "2001:db8::7", body: "{}" }]);
  assert.deepEqual(names, ["relay"]);
  const broken = { RELAY: { idFromName: () => { throw new Error("secret detail"); } } };
  const failed = await worker.fetch(new Request("https://push.example.test/v1/push", { method: "POST", body: "{}" }), broken);
  assert.equal(failed.status, 500);
  assert.doesNotMatch(await failed.text(), /secret detail/);
});

test("the main module exports only the handler and the object class, as the Workers runtime requires", () => {
  assert.deepEqual(Object.keys(main).sort(), ["Relay", "default"]);
  assert.equal(main.Relay, Relay);
  assert.equal(typeof main.default.fetch, "function");
});

test("the object prunes on its alarm and keeps the alarm only while rows are left", async () => {
  let now = 1_000_000;
  const relay = object(() => now);
  const who = await install();
  await relay.fetch(await enrolment(who));
  assert.notEqual(await relay.ctx.storage.getAlarm(), null);
  now += 200 * 86400;
  await relay.ctx.storage.setAlarm(null);
  await relay.alarm();
  assert.equal(await relay.ctx.storage.getAlarm(), null);
  assert.equal(relay.store.prune(), 0);
});

test("handle on the SQLite store answers like any store", async () => {
  const store = new SqlStore(storage().sql, () => 1_000_000);
  const who = await install();
  const answer = await handle(await enrolment(who), { store, now: () => 1_000_000, apns: async () => ({ status: 200 }) });
  assert.equal(answer.status, 200);
  assert.equal(await store.get(`install:${who.id}`), b64url(who.raw));
});
