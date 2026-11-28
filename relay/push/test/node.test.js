// The container variant (ADR 0176): the file store keeps routing privately, APNs is reached over HTTP/2, and the
// server hands each request to the same `handle` the Worker uses.
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http2";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { clientAddress, FileStore, http2Fetcher, relayServer } from "../src/node.js";
import { b64url, installId, signedText } from "../src/relay.js";

const scratch = () => mkdtempSync(join(tmpdir(), "relay-"));

test("the file store persists privately and drops expired entries", async () => {
  let now = 100;
  const path = join(scratch(), "state", "relay.json");
  const store = new FileStore(path, () => now);
  await store.put("route:a", "x");
  await store.put("limit:a", "1", { expirationTtl: 60 });
  assert.equal(statSync(path).mode & 0o777, 0o600);
  assert.equal(statSync(join(path, "..")).mode & 0o777, 0o700);
  const again = new FileStore(path, () => now);
  assert.equal(await again.get("route:a"), "x");
  now = 161;
  assert.equal(await again.get("limit:a"), null);
  await again.delete("route:a");
  assert.deepEqual(JSON.parse(readFileSync(path, "utf8")), {});
});

test("APNs is reached over HTTP/2 with the request's method, path, headers and body", async () => {
  const seen = [];
  const server = createServer((request, response) => {
    let body = "";
    request.on("data", (chunk) => {
      body += chunk;
    });
    request.on("end", () => {
      seen.push({ method: request.method, path: request.url, topic: request.headers["apns-topic"], body });
      response.writeHead(400, { "content-type": "application/json" });
      response.end('{"reason":"BadDeviceToken"}');
    });
  });
  await new Promise((resolve) => server.listen(0, resolve));
  const fetcher = http2Fetcher();
  try {
    const answer = await fetcher(`http://localhost:${server.address().port}/3/device/abc`, {
      method: "POST",
      headers: { "apns-topic": "team.example.app" },
      body: '{"aps":{}}',
    });
    assert.equal(answer.status, 400);
    assert.deepEqual(await answer.json(), { reason: "BadDeviceToken" });
    assert.deepEqual(seen, [{ method: "POST", path: "/3/device/abc", topic: "team.example.app", body: '{"aps":{}}' }]);
  } finally {
    fetcher.close();
    server.close();
  }
});

test("the server runs the relay: an install enrols, a body too large is refused", async () => {
  const store = new FileStore(join(scratch(), "relay.json"));
  const server = relayServer({ store, apns: async () => ({ status: 200 }), topic: "team.example.app" });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    const pair = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
    const raw = new Uint8Array(await crypto.subtle.exportKey("raw", pair.publicKey));
    const body = new TextEncoder().encode(JSON.stringify({ public_key: b64url(raw) }));
    const timestamp = String(Math.floor(Date.now() / 1000));
    const text = await signedText("POST", "/v1/installs", timestamp, body);
    const signature = new Uint8Array(await crypto.subtle.sign({ name: "Ed25519" }, pair.privateKey, text));
    const enrolled = await fetch(`${base}/v1/installs`, {
      method: "POST",
      body,
      headers: {
        "heinzel-install": await installId(raw),
        "heinzel-timestamp": timestamp,
        "heinzel-signature": b64url(signature),
      },
    });
    assert.equal(enrolled.status, 200);
    assert.deepEqual(await enrolled.json(), { install: await installId(raw) });
    const large = await fetch(`${base}/v1/push`, { method: "POST", body: "x".repeat(5000) });
    assert.equal(large.status, 413);
  } finally {
    server.close();
  }
});

test("a malformed signature gets a 401 and the same server keeps answering", async () => {
  const store = new FileStore(join(scratch(), "relay.json"));
  const server = relayServer({
    store,
    apns: async () => {
      throw new Error("GOAWAY");
    },
    topic: "team.example.app",
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    const pair = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
    const raw = new Uint8Array(await crypto.subtle.exportKey("raw", pair.publicKey));
    const headers = {
      "heinzel-install": await installId(raw),
      "heinzel-timestamp": String(Math.floor(Date.now() / 1000)),
      "heinzel-signature": "A",
    };
    const bad = await fetch(`${base}/v1/installs`, { method: "POST", headers, body: JSON.stringify({ public_key: b64url(raw) }) });
    assert.equal(bad.status, 401);
    assert.equal((await fetch(`${base}/v1/nothing`, { method: "POST", body: "{}" })).status, 401);
  } finally {
    server.close();
  }
});

test("behind a trusted proxy the right-most forwarded address counts, else the socket's", () => {
  const incoming = (header) => ({ headers: { "x-forwarded-for": header }, socket: { remoteAddress: "192.0.2.1" } });
  assert.equal(clientAddress(incoming("10.0.0.7, 203.0.113.9"), true), "203.0.113.9");
  assert.equal(clientAddress(incoming("10.0.0.7, 203.0.113.9"), false), "192.0.2.1");
  assert.equal(clientAddress(incoming(undefined), true), "192.0.2.1");
});

test("counters and seen signatures stay in memory; the file holds only routing", async () => {
  const path = join(scratch(), "relay.json");
  const store = new FileStore(path);
  await store.put("limit:x:3600:1", "5", { expirationTtl: 60 });
  await store.put("seen:abc", "1", { expirationTtl: 600 });
  await store.put("route:r", "{}", { expirationTtl: 60 });
  assert.equal(await store.get("limit:x:3600:1"), "5");
  assert.deepEqual(Object.keys(JSON.parse(readFileSync(path, "utf8"))), ["route:r"]);
});

test("expired counters and seen signatures leave memory by time bucket, without walking the whole map", async () => {
  let now = 1_000;
  const store = new FileStore(join(scratch(), "relay.json"), () => now);
  for (let index = 0; index < 500; index++) await store.put(`seen:${index}`, "1", { expirationTtl: 600 });
  await store.put("limit:keep", "1", { expirationTtl: 7200 });
  assert.equal(store.memory.size, 501);
  now += 601 + 60;
  await store.put("seen:new", "1", { expirationTtl: 600 });
  assert.equal(store.memory.size, 2, "the expired bucket went at once");
  assert.equal(await store.get("limit:keep"), "1");
});
