// The Heinzel push relay (ADR 0176): the only holder of the APNs auth key. Each hz install enrols an Ed25519 key,
// signs every request with it, registers its devices' APNs tokens under random route ids, and sends ciphertext only.
// The relay keeps route -> install, token, environment and topic; it never stores or logs a payload.
//
// The APNs key is Production-only and topic-specific: only `production` routes of the configured topic (APNS_TOPIC)
// are accepted. Debug and development builds use the sandbox and can't receive pushes until a sandbox key is added.
//
// Pure of the platform: `handle(request, env, deps)` takes the storage, clock and APNs sender, so the tests run it in
// Node with fakes and the Worker entry (worker.js) passes Cloudflare's KV and fetch.

export const MAX_BODY = 4096;
export const MAX_CIPHERTEXT = 3600; // base64url of the 3,000-byte payload, its HPKE key and tag, with room to spare
export const SKEW_SECONDS = 300;
export const LIMITS = Object.freeze({
  enrol: { per: 3600, max: 20 }, // per client address
  installHour: { per: 3600, max: 300 },
  installDay: { per: 86400, max: 3000 },
  route: { per: 3600, max: 60 },
});
export const PLACEHOLDER = Object.freeze({ title: "Heinzel", body: "New notice" });

const ID = /^[A-Za-z0-9_-]{16,64}$/;
const TOKEN = /^[0-9a-f]{64,200}$/;
const TOPIC = /^[A-Za-z0-9.-]{3,155}$/;
const B64URL = /^[A-Za-z0-9_-]+$/;
const encoder = new TextEncoder();

/** base64url without padding, as every key, id and ciphertext travels. */
export function b64url(bytes) {
  let text = "";
  for (const byte of new Uint8Array(bytes)) text += String.fromCharCode(byte);
  return btoa(text).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

export function fromB64url(text) {
  if (!B64URL.test(text)) throw new Error("not base64url");
  const binary = atob(text.replaceAll("-", "+").replaceAll("_", "/") + "===".slice((text.length + 3) % 4));
  return Uint8Array.from(binary, (char) => char.charCodeAt(0));
}

async function sha256(bytes) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
}

/** The install id: the first 16 bytes of SHA-256 of its raw Ed25519 public key, base64url. */
export async function installId(publicKey) {
  return b64url((await sha256(publicKey)).slice(0, 16));
}

/** What an install signs: version, method, path, timestamp and the hex SHA-256 of the body, one per line. */
export async function signedText(method, path, timestamp, body) {
  const digest = Array.from(await sha256(body), (byte) => byte.toString(16).padStart(2, "0")).join("");
  return encoder.encode(`heinzel-push-v1\n${method}\n${path}\n${timestamp}\n${digest}`);
}

const json = (status, value, headers = {}) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store", ...headers },
  });
const refuse = (status, error, headers) => json(status, { error }, headers);

async function verify(publicKey, signature, text) {
  try {
    const key = await crypto.subtle.importKey("raw", publicKey, { name: "Ed25519" }, false, ["verify"]);
    return await crypto.subtle.verify({ name: "Ed25519" }, key, signature, text);
  } catch {
    return false;
  }
}

/** Count one use in a fixed window; false once `max` were used. KV is eventually consistent: limits are approximate. */
async function allowed(store, scope, limit, now) {
  const window = Math.floor(now / limit.per);
  const key = `limit:${scope}:${limit.per}:${window}`;
  const used = Number((await store.get(key)) ?? "0");
  if (used >= limit.max) return false;
  await store.put(key, String(used + 1), { expirationTtl: Math.max(60, limit.per * 2) });
  return true;
}

async function readBody(request) {
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (declared > MAX_BODY) return null;
  const bytes = new Uint8Array(await request.arrayBuffer());
  return bytes.byteLength > MAX_BODY ? null : bytes;
}

function parse(bytes) {
  try {
    const value = JSON.parse(new TextDecoder().decode(bytes));
    return value && typeof value === "object" && !Array.isArray(value) ? value : null;
  } catch {
    return null;
  }
}

/** The signing install, or a refusal: the key it enrolled, a signature over this exact request, a fresh timestamp. */
async function authenticate(request, path, body, store, now, publicKey) {
  const id = request.headers.get("heinzel-install") ?? "";
  const timestamp = request.headers.get("heinzel-timestamp") ?? "";
  const signature = request.headers.get("heinzel-signature") ?? "";
  if (!ID.test(id) || !/^[0-9]{1,12}$/.test(timestamp) || !B64URL.test(signature)) return null;
  if (Math.abs(now - Number(timestamp)) > SKEW_SECONDS) return null;
  const key = publicKey ?? (await store.get(`install:${id}`));
  if (!key) return null;
  const raw = typeof key === "string" ? fromB64url(key) : key;
  if ((await installId(raw)) !== id) return null;
  const text = await signedText(request.method, path, timestamp, body);
  return (await verify(raw, fromB64url(signature), text)) ? id : null;
}

/** The APNs request for a push; the relay adds nothing a reader could use but the fixed placeholder. */
export function apnsRequest(route, push) {
  const alert = push.kind === "alert";
  const aps = alert ? { alert: PLACEHOLDER, "mutable-content": 1 } : { "content-available": 1 };
  const headers = {
    "apns-topic": route.topic,
    "apns-push-type": alert ? "alert" : "background",
    "apns-priority": alert ? "10" : "5",
    "apns-expiration": String(push.expires),
  };
  if (push.collapse) headers["apns-collapse-id"] = push.collapse;
  return { token: route.token, environment: route.environment, headers, payload: { aps, e: push.ciphertext } };
}

/**
 * Answer one request. `deps`: `store` (get/put/delete of strings, KV-shaped), `now()` in seconds, `apns(request)`
 * resolving to `{status, reason}`, `client` (the caller's address, for the enrolment limit) and `topic` (the one bundle
 * id the APNs key serves).
 */
export async function handle(request, deps) {
  const { store, now: clock, apns, client, topic: allowedTopic } = deps;
  const now = clock();
  const url = new URL(request.url);
  const path = url.pathname;
  if (url.search) return refuse(400, "no query parameters");
  const body = await readBody(request);
  if (body === null) return refuse(413, "body too large");

  if (request.method === "POST" && path === "/v1/installs") {
    if (!(await allowed(store, `enrol:${client ?? "unknown"}`, LIMITS.enrol, now)))
      return refuse(429, "too many enrolments", { "retry-after": String(LIMITS.enrol.per) });
    const value = parse(body);
    let publicKey;
    try {
      publicKey = fromB64url(String(value?.public_key ?? ""));
    } catch {
      return refuse(400, "invalid public key");
    }
    if (publicKey.byteLength !== 32) return refuse(400, "invalid public key");
    const id = await authenticate(request, path, body, store, now, publicKey);
    if (id === null) return refuse(401, "unauthenticated");
    await store.put(`install:${id}`, b64url(publicKey));
    return json(200, { install: id });
  }

  const id = await authenticate(request, path, body, store, now);
  if (id === null) return refuse(401, "unauthenticated");

  const routeMatch = /^\/v1\/routes\/([A-Za-z0-9_-]{16,64})$/.exec(path);
  if (routeMatch) {
    const key = `route:${routeMatch[1]}`;
    const existing = parse(encoder.encode((await store.get(key)) ?? "null"));
    if (existing && existing.install !== id) return refuse(404, "no such route");
    if (request.method === "DELETE") {
      if (existing) await store.delete(key);
      return json(200, { deleted: Boolean(existing) });
    }
    if (request.method !== "PUT") return refuse(405, "method not allowed");
    const value = parse(body);
    const token = String(value?.token ?? "");
    const environment = value?.environment;
    const topic = String(value?.topic ?? "");
    if (!TOKEN.test(token) || !TOPIC.test(topic)) return refuse(400, "invalid route");
    if (!allowedTopic) return refuse(503, "relay has no APNs topic configured");
    if (environment !== "production")
      return refuse(400, "only production builds can receive pushes: the APNs key is production-only");
    if (topic !== allowedTopic) return refuse(400, "this relay's APNs key serves another topic");
    await store.put(key, JSON.stringify({ install: id, token, environment, topic }));
    return json(200, { route: routeMatch[1] });
  }

  if (request.method === "POST" && path === "/v1/push") {
    const value = parse(body);
    const routeId = String(value?.route ?? "");
    const ciphertext = String(value?.ciphertext ?? "");
    const collapse = value?.collapse === undefined ? undefined : String(value.collapse);
    const kind = value?.kind;
    if (
      !ID.test(routeId) ||
      !B64URL.test(ciphertext) ||
      ciphertext.length > MAX_CIPHERTEXT ||
      (collapse !== undefined && !/^[A-Za-z0-9_-]{8,64}$/.test(collapse)) ||
      !["alert", "background"].includes(kind)
    )
      return refuse(400, "invalid push");
    const route = parse(encoder.encode((await store.get(`route:${routeId}`)) ?? "null"));
    if (!route || route.install !== id) return refuse(404, "no such route");
    for (const [scope, limit] of [
      [`install:${id}`, LIMITS.installHour],
      [`install:${id}`, LIMITS.installDay],
      [`route:${routeId}`, LIMITS.route],
    ])
      if (!(await allowed(store, scope, limit, now)))
        return refuse(429, "too many pushes", { "retry-after": String(limit.per) });
    const expires = now + 12 * 3600; // a notice older than 12 hours no longer pops up (ADR 0043)
    const answer = await apns(apnsRequest(route, { kind, ciphertext, collapse, expires }));
    if (answer.status === 410 || answer.reason === "BadDeviceToken" || answer.reason === "Unregistered") {
      await store.delete(`route:${routeId}`);
      return refuse(410, "device unregistered");
    }
    if (answer.status !== 200) return refuse(502, "apns refused");
    return json(200, { sent: true });
  }

  return refuse(404, "not found");
}
