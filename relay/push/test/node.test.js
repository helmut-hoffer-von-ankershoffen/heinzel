// The container variant (ADR 0176): the file store keeps routing privately, APNs is reached over HTTP/2, and the
// server hands each request to the same `handle` the Worker uses.
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http2";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { FileStore, http2Fetcher, relayServer } from "../src/node.js";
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
