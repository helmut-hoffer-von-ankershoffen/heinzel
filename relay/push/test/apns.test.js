// The APNs sender: an ES256 provider token from the key the Worker holds as a secret, reused within its hour, and the
// request to the host of the route's environment.
import assert from "node:assert/strict";
import { test } from "node:test";
import { createApns } from "../src/apns.js";
import { fromB64url } from "../src/relay.js";

async function secrets() {
  const pair = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, true, ["sign", "verify"]);
  const pkcs8 = Buffer.from(await crypto.subtle.exportKey("pkcs8", pair.privateKey)).toString("base64");
  return { pair, env: { APNS_KEY: pkcs8, APNS_KEY_ID: "KEYID12345", APNS_TEAM_ID: "TEAMID1234" } };
}

const request = (environment = "production") => ({
  token: "ab".repeat(32),
  environment,
  headers: { "apns-topic": "team.example.app", "apns-push-type": "alert" },
  payload: { aps: { "content-available": 1 }, e: "Y2lwaGVy" },
});

test("a push goes to the environment's host with a signed provider token", async () => {
  const { pair, env } = await secrets();
  const calls = [];
  let now = 1_000_000;
  const apns = createApns(env, async (url, init) => {
    calls.push({ url, init });
    return new Response(null, { status: 200 });
  }, () => now);
  assert.deepEqual(await apns(request()), { status: 200, reason: undefined });
  assert.equal(calls[0].url, `https://api.push.apple.com/3/device/${"ab".repeat(32)}`);
  assert.equal(calls[0].init.headers["apns-topic"], "team.example.app");
  const jwt = calls[0].init.headers.authorization.replace(/^bearer /, "");
  const [header, claims, signature] = jwt.split(".");
  assert.deepEqual(JSON.parse(new TextDecoder().decode(fromB64url(header))), { alg: "ES256", kid: "KEYID12345" });
  assert.deepEqual(JSON.parse(new TextDecoder().decode(fromB64url(claims))), { iss: "TEAMID1234", iat: 1_000_000 });
  const valid = await crypto.subtle.verify(
    { name: "ECDSA", hash: "SHA-256" },
    pair.publicKey,
    fromB64url(signature),
    new TextEncoder().encode(`${header}.${claims}`),
  );
  assert.ok(valid);
  now += 40 * 60;
  await apns(request("sandbox"));
  assert.equal(calls[1].url, `https://api.sandbox.push.apple.com/3/device/${"ab".repeat(32)}`);
  assert.equal(calls[1].init.headers.authorization, calls[0].init.headers.authorization);
  now += 20 * 60;
  await apns(request());
  assert.notEqual(calls[2].init.headers.authorization, calls[0].init.headers.authorization);
});

test("APNs' reason is passed on, never the payload", async () => {
  const { env } = await secrets();
  const apns = createApns(env, async () => Response.json({ reason: "BadDeviceToken" }, { status: 400 }), () => 1);
  assert.deepEqual(await apns(request()), { status: 400, reason: "BadDeviceToken" });
});

test("without the APNs secrets nothing is sent", async () => {
  let called = false;
  const apns = createApns({}, async () => {
    called = true;
    return new Response(null);
  });
  assert.deepEqual(await apns(request()), { status: 503, reason: "NotConfigured" });
  assert.equal(called, false);
});

test("a transport error is a 502 and an expired provider token is signed anew", async () => {
  const { env } = await secrets();
  const tokens = [];
  let answer = () => Response.json({ reason: "ExpiredProviderToken" }, { status: 403 });
  const apns = createApns(env, async (_url, init) => {
    tokens.push(init.headers.authorization);
    return answer();
  }, () => 1_000_000);
  assert.deepEqual(await apns(request()), { status: 403, reason: "ExpiredProviderToken" });
  answer = () => new Response(null, { status: 200 });
  await apns(request());
  assert.equal(tokens.length, 2);
  // Same second, same claims: the new token is signed again, not taken from the cache (ECDSA signatures differ).
  assert.notEqual(tokens[0], tokens[1]);
  const broken = createApns(env, async () => {
    throw new Error("ECONNRESET");
  });
  assert.deepEqual(await broken(request()), { status: 502, reason: "Transport" });
});
