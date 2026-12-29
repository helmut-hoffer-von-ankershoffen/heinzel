// The Heinzel push relay (ADR 0176): the only holder of the APNs auth key. Each hz install enrols an Ed25519 key,
// signs every request with it, registers its devices' APNs tokens under random route ids, and sends ciphertext only.
// The relay keeps route -> install, token, environment and topic; it never stores or logs a payload.
//
// The APNs key is Production-only and topic-specific: only `production` routes of the configured topic (APNS_TOPIC)
// are accepted. Debug and development builds use the sandbox and can't receive pushes until a sandbox key is added.
//
// Bounded: at most MAX_ROUTES routes per install, route writes and pushes rate-limited, routes and install keys expire
// unless refreshed (the apps register again on every launch). A signed request is accepted once: its signature is
// remembered for twice the clock skew, so a replay inside the window is refused.
//
// Widgets (off unless the platform sets `widgets`): a route of the topic `APNS_TOPIC.push-type.widgets` can be asked to
// look again. That push is always the same fixed body, so the relay learns when something changed and nothing else. It
// has its own path and its own limits: whatever widgets do, the notices keep all of theirs.
//
// Pure of the platform: `handle(request, deps)` takes the storage, clock and APNs sender, so the tests run it in
// Node with fakes, the Worker (worker.js) runs it in one SQLite-backed Durable Object (store.js) and the container
// (node.js) with a file. It never throws: anything unexpected answers 500 without detail.

export const MAX_BODY = 4096;
export const MAX_CIPHERTEXT = 3600; // base64url of the 2,600-byte payload, its HPKE key and tag, with room to spare
export const SKEW_SECONDS = 300;
export const MAX_ROUTES = 20;
export const ROUTE_TTL = 60 * 86400;
export const INSTALL_TTL = 90 * 86400;
export const LIMITS = Object.freeze({
  enrol: { per: 3600, max: 20 }, // per client address
  requests: { per: 60, max: 120 }, // per install, every signed request, before its signature is remembered
  routeWrites: { per: 3600, max: 60 }, // per install: PUT and DELETE
  installHour: { per: 3600, max: 300 },
  installDay: { per: 86400, max: 3000 },
  route: { per: 3600, max: 60 },
  // Widgets count apart. The two for all installs together keep the store's daily rows for the notices. An install none
  // of whose widget pushes Apple ever took counts among the new ones: made-up tokens can't use up what real devices need.
  widgetRequests: { per: 60, max: 40 },
  widgetMinute: { per: 60, max: 1 },
  widgetDay: { per: 86400, max: 100 },
  widgetInstallDay: { per: 86400, max: 500 },
  widgetAllDay: { per: 86400, max: 2000 },
  widgetNewDay: { per: 86400, max: 5 },
  widgetNewAllDay: { per: 86400, max: 200 },
});
export const WIDGET_TOPIC = ".push-type.widgets";
const WIDGET_PATH = "/v1/widget-pushes";
const WIDGET_ALL = ["widget-all", LIMITS.widgetAllDay];
export const PLACEHOLDER = Object.freeze({ title: "Heinzel", body: "New notice" });

const ID = /^[A-Za-z0-9_-]{16,64}$/;
const TOKEN = /^[0-9a-f]{64,200}$/;
const TOPIC = /^[A-Za-z0-9.-]{3,155}$/;
const B64URL = /^[A-Za-z0-9_-]+$/;
const SIGNATURE = /^[A-Za-z0-9_-]{86}$/; // 64 bytes
const KEY_HINT = /^[A-Za-z0-9_-]{8,24}$/;
const encoder = new TextEncoder();

/** base64url without padding, as every key, id and ciphertext travels. */
export function b64url(bytes) {
  let text = "";
  for (const byte of new Uint8Array(bytes)) text += String.fromCharCode(byte);
  return btoa(text).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

/** The bytes of base64url text, or null when it isn't valid base64url: never throws. */
export function fromB64url(text) {
  if (typeof text !== "string" || !B64URL.test(text) || text.length % 4 === 1) return null;
  try {
    const binary = atob(text.replaceAll("-", "+").replaceAll("_", "/") + "===".slice((text.length + 3) % 4));
    return Uint8Array.from(binary, (char) => char.charCodeAt(0));
  } catch {
    return null;
  }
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
export const internalError = () => refuse(500, "internal error");
export const tooLarge = () => refuse(413, "body too large");

async function verify(publicKey, signature, text) {
  try {
    const key = await crypto.subtle.importKey("raw", publicKey, { name: "Ed25519" }, false, ["verify"]);
    return await crypto.subtle.verify({ name: "Ed25519" }, key, signature, text);
  } catch {
    return false;
  }
}

/**
 * Count one use in a fixed window; false once `max` were used. Exact: both stores answer get and put without yielding
 * to another request (the Durable Object's synchronous SQLite, the container's memory), so nothing runs in between.
 */
async function allowed(store, scope, limit, now) {
  const key = windowKey(scope, limit, now);
  const used = Number((await store.get(key)) ?? "0");
  if (used >= limit.max) return false;
  await store.put(key, String(used + 1), { expirationTtl: Math.max(60, limit.per * 2) });
  return true;
}

const windowKey = (scope, limit, now) => `limit:${scope}:${limit.per}:${Math.floor(now / limit.per)}`;

/** The first of these limits that is used up, or null; it counts nothing. */
async function usedUp(store, limits, now) {
  for (const [scope, limit] of limits)
    if (Number((await store.get(windowKey(scope, limit, now))) ?? "0") >= limit.max) return limit;
  return null;
}

/**
 * The body, or null once it passes MAX_BODY: a declared length over it is refused unread, and the stream is read
 * chunk by chunk and cancelled at the first byte too many, so an unannounced large body is never held whole.
 */
export async function readBody(request) {
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (declared > MAX_BODY) return null;
  if (!request.body) return new Uint8Array(0);
  const reader = request.body.getReader();
  const bytes = new Uint8Array(MAX_BODY);
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return bytes.slice(0, size);
    if (size + value.byteLength > MAX_BODY) {
      await reader.cancel().catch(() => {});
      return null;
    }
    bytes.set(value, size);
    size += value.byteLength;
  }
}

/**
 * Whom an enrolment counts against: an IPv4 address as it is, an IPv6 address by its /64 (one host usually holds a
 * whole /64, so counting single addresses would let it enrol without limit), an IPv4-mapped IPv6 address as IPv4.
 */
export function clientScope(address) {
  const text = String(address ?? "").trim().toLowerCase().replace(/%.*$/, "");
  if (!text) return "unknown";
  const mapped = /^::ffff:(\d{1,3}(?:\.\d{1,3}){3})$/.exec(text);
  if (mapped) return mapped[1];
  if (!text.includes(":")) return text;
  const halves = text.split("::");
  if (halves.length > 2) return text;
  const left = halves[0] ? halves[0].split(":") : [];
  const right = halves.length === 2 && halves[1] ? halves[1].split(":") : [];
  const missing = 8 - left.length - right.length;
  if (halves.length === 1 ? missing !== 0 : missing < 1) return text;
  const groups = [...left, ...Array(missing).fill("0"), ...right];
  if (!groups.every((group) => /^[0-9a-f]{1,4}$/.test(group))) return text;
  return `${groups.slice(0, 4).map((group) => group.replace(/^0+(?=.)/, "")).join(":")}::/64`;
}

function parse(bytes) {
  try {
    const value = JSON.parse(new TextDecoder().decode(bytes));
    return value && typeof value === "object" && !Array.isArray(value) ? value : null;
  } catch {
    return null;
  }
}

async function stored(store, key) {
  return parse(encoder.encode((await store.get(key)) ?? "null"));
}

/**
 * The signing install, or null: the key it enrolled, a 64-byte signature over this exact request, a fresh timestamp,
 * and a signature not seen before within the window (a replay is refused: `replayed` is true then).
 */
async function authenticate(request, path, body, store, now, publicKey) {
  const id = request.headers.get("heinzel-install") ?? "";
  const timestamp = request.headers.get("heinzel-timestamp") ?? "";
  const signature = request.headers.get("heinzel-signature") ?? "";
  if (!ID.test(id) || !/^[0-9]{1,12}$/.test(timestamp) || !SIGNATURE.test(signature)) return { id: null };
  if (Math.abs(now - Number(timestamp)) > SKEW_SECONDS) return { id: null };
  const key = publicKey ?? fromB64url((await store.get(`install:${id}`)) ?? "");
  const raw = fromB64url(signature);
  if (!key || key.byteLength !== 32 || !raw || raw.byteLength !== 64) return { id: null };
  // The last of 86 characters carries 4 unused bits: 16 spellings decode to the same 64 bytes. Only the canonical
  // one is accepted, so a replay can't pass as a new signature (the seen key is the canonical text too).
  if (b64url(raw) !== signature) return { id: null };
  if ((await installId(key)) !== id) return { id: null };
  const text = await signedText(request.method, path, timestamp, body);
  if (!(await verify(key, raw, text))) return { id: null };
  const [scope, limit] = path === WIDGET_PATH ? ["widget-requests", LIMITS.widgetRequests] : ["requests", LIMITS.requests];
  if (!(await allowed(store, `${scope}:${id}`, limit, now))) return { id: null, limited: true };
  const seen = `seen:${b64url(raw)}`;
  if (await store.get(seen)) return { id: null, replayed: true };
  await store.put(seen, "1", { expirationTtl: 2 * SKEW_SECONDS });
  return { id };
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
  const payload = { aps, e: push.ciphertext };
  if (push.hint) payload.k = push.hint; // which of the device's keys opens it: an opaque digest of its public key
  return { token: route.token, environment: route.environment, headers, payload };
}

/** The APNs request that makes a device's widgets look again: always the same words, with nothing from the install. */
export function widgetRequest(route, now) {
  return {
    token: route.token,
    environment: route.environment,
    headers: {
      "apns-topic": route.topic,
      "apns-push-type": "widgets",
      "apns-priority": "5",
      "apns-expiration": String(now + 3600), // later than that the widget has looked by itself
    },
    payload: { aps: { "content-changed": true } },
  };
}

async function enrol(request, path, body, deps, now) {
  const { store, client } = deps;
  if (!(await allowed(store, `enrol:${clientScope(client)}`, LIMITS.enrol, now)))
    return refuse(429, "too many enrolments", { "retry-after": String(LIMITS.enrol.per) });
  const publicKey = fromB64url(String(parse(body)?.public_key ?? ""));
  if (!publicKey || publicKey.byteLength !== 32) return refuse(400, "invalid public key");
  const { id, replayed } = await authenticate(request, path, body, store, now, publicKey);
  if (replayed) return refuse(409, "replayed request");
  if (id === null) return refuse(401, "unauthenticated");
  await store.put(`install:${id}`, b64url(publicKey), { expirationTtl: INSTALL_TTL });
  return json(200, { install: id });
}

async function routes(store, id) {
  const list = (await stored(store, `routes:${id}`))?.routes;
  return Array.isArray(list) ? list.filter((route) => ID.test(String(route))) : [];
}

async function writeRoute(request, routeId, body, deps, id, now) {
  const { store, topic: allowedTopic, widgets } = deps;
  if (!(await allowed(store, `writes:${id}`, LIMITS.routeWrites, now)))
    return refuse(429, "too many route changes", { "retry-after": String(LIMITS.routeWrites.per) });
  const key = `route:${routeId}`;
  const existing = await stored(store, key);
  if (existing && existing.install !== id) return refuse(404, "no such route");
  let owned = await routes(store, id);
  if (request.method === "DELETE") {
    if (existing) await store.delete(key);
    if (owned.includes(routeId))
      await store.put(`routes:${id}`, JSON.stringify({ routes: owned.filter((r) => r !== routeId) }), {
        expirationTtl: INSTALL_TTL,
      });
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
  if (topic !== allowedTopic && !(widgets === true && topic === allowedTopic + WIDGET_TOPIC))
    return refuse(400, "this relay's APNs key serves another topic");
  // Else a route counted under one topic could be turned into one of the other, past that topic's cap.
  if (existing && existing.topic !== topic && [existing.topic, topic].includes(allowedTopic + WIDGET_TOPIC))
    return refuse(409, "a route keeps its topic: delete it first");
  if (!owned.includes(routeId)) {
    // Routes that expired are forgotten here, so the cap counts only the ones still kept.
    // A device's widgets have a route beside its notices, so each topic has its own cap.
    const alive = [];
    let same = 0;
    for (const route of owned) {
      const kept = await stored(store, `route:${route}`);
      if (!kept) continue;
      alive.push(route);
      if (kept.topic === topic) same += 1;
    }
    owned = alive;
    if (same >= MAX_ROUTES) return refuse(409, "too many routes for this install");
    owned.push(routeId);
  }
  await store.put(key, JSON.stringify({ install: id, token, environment, topic }), { expirationTtl: ROUTE_TTL });
  await store.put(`routes:${id}`, JSON.stringify({ routes: owned }), { expirationTtl: INSTALL_TTL });
  const installKey = await store.get(`install:${id}`);
  if (installKey) await store.put(`install:${id}`, installKey, { expirationTtl: INSTALL_TTL }); // kept while used
  return json(200, { route: routeId });
}

async function push(body, deps, id, now) {
  const { store, apns } = deps;
  const value = parse(body);
  const routeId = String(value?.route ?? "");
  const ciphertext = String(value?.ciphertext ?? "");
  const collapse = value?.collapse === undefined ? undefined : String(value.collapse);
  const hint = value?.hint === undefined ? undefined : String(value.hint);
  const kind = value?.kind;
  if (
    !ID.test(routeId) ||
    !B64URL.test(ciphertext) ||
    ciphertext.length > MAX_CIPHERTEXT ||
    (collapse !== undefined && !/^[A-Za-z0-9_-]{8,64}$/.test(collapse)) ||
    (hint !== undefined && !KEY_HINT.test(hint)) ||
    !["alert", "background"].includes(kind)
  )
    return refuse(400, "invalid push");
  const route = await stored(store, `route:${routeId}`);
  if (!route || route.install !== id || route.topic.endsWith(WIDGET_TOPIC)) return refuse(404, "no such route");
  for (const [scope, limit] of [
    [`install:${id}`, LIMITS.installHour],
    [`install:${id}`, LIMITS.installDay],
    [`route:${routeId}`, LIMITS.route],
  ])
    if (!(await allowed(store, scope, limit, now)))
      return refuse(429, "too many pushes", { "retry-after": String(limit.per) });
  const expires = now + 12 * 3600; // a notice older than 12 hours no longer pops up (ADR 0043)
  return deliver(store, apns, routeId, apnsRequest(route, { kind, ciphertext, collapse, expires, hint }));
}

/** Hand it to APNs once; a device Apple no longer knows loses its route. */
async function deliver(store, apns, routeId, message) {
  let answer;
  try {
    answer = await apns(message);
  } catch {
    answer = { status: 502, reason: "Transport" };
  }
  if (answer.status === 410 || answer.reason === "BadDeviceToken" || answer.reason === "Unregistered") {
    await store.delete(`route:${routeId}`);
    return refuse(410, "device unregistered");
  }
  if (answer.status !== 200) return refuse(502, "apns refused");
  return json(200, { sent: true });
}

async function widgetPush(body, deps, id, now) {
  const { store, apns, topic } = deps;
  const value = parse(body);
  const routeId = String(value?.route ?? "");
  // Only the route and hz's nonce: a card, a count or a name must not even arrive here.
  if (!ID.test(routeId) || Object.keys(value ?? {}).some((key) => key !== "route" && key !== "nonce"))
    return refuse(400, "invalid push");
  const route = await stored(store, `route:${routeId}`);
  if (!route || route.install !== id || route.topic !== topic + WIDGET_TOPIC) return refuse(404, "no such route");
  const known = `widget-known:${id}`;
  const today = Math.floor(now / 86400);
  const knownSince = await store.get(known); // the day of its last writing
  const isKnown = Boolean(knownSince);
  const limits = [
    ...(isKnown ? [WIDGET_ALL] : [["widget-new-all", LIMITS.widgetNewAllDay], [`widget-new:${id}`, LIMITS.widgetNewDay]]),
    [`widget-install:${id}`, LIMITS.widgetInstallDay],
    [`widget-day:${routeId}`, LIMITS.widgetDay],
    [`widget-minute:${routeId}`, LIMITS.widgetMinute],
  ];
  const full = await usedUp(store, limits, now); // looked at first, so a refusal writes no counter
  if (full) return refuse(429, "too many pushes", { "retry-after": String(full.per) });
  for (const [scope, limit] of limits) await allowed(store, scope, limit, now);
  const sent = await deliver(store, apns, routeId, widgetRequest(route, now));
  // Written again once a week, so an install in use never falls back among the new ones.
  if (sent.status === 200 && !(today - Number(knownSince) < 7))
    await store.put(known, String(today), { expirationTtl: ROUTE_TTL });
  return sent;
}

async function answer(request, deps) {
  const now = deps.now();
  const url = new URL(request.url);
  const path = url.pathname;
  if (url.search) return refuse(400, "no query parameters");
  const body = await readBody(request);
  if (body === null) return tooLarge();
  if (request.method === "POST" && path === "/v1/installs") return enrol(request, path, body, deps, now);
  const forWidgets = request.method === "POST" && path === WIDGET_PATH && deps.widgets === true;
  // Once the day is used up, asking costs nothing more: not even the note that this request was seen.
  if (forWidgets && (await usedUp(deps.store, [WIDGET_ALL], now)))
    return refuse(429, "too many pushes", { "retry-after": String(LIMITS.widgetAllDay.per) });
  const { id, replayed, limited } = await authenticate(request, path, body, deps.store, now);
  if (limited) return refuse(429, "too many requests", { "retry-after": String(LIMITS.requests.per) });
  if (replayed) return refuse(409, "replayed request");
  if (id === null) return refuse(401, "unauthenticated");
  const routeMatch = /^\/v1\/routes\/([A-Za-z0-9_-]{16,64})$/.exec(path);
  if (routeMatch) return writeRoute(request, routeMatch[1], body, deps, id, now);
  if (request.method === "POST" && path === "/v1/push") return push(body, deps, id, now);
  if (forWidgets) return widgetPush(body, deps, id, now);
  return refuse(404, "not found");
}

/**
 * Answer one request; never throws. `deps`: `store` (get/put/delete of strings with `expirationTtl`),
 * `now()` in seconds, `apns(request)` resolving to `{status, reason}`, `client` (the caller's address, for the
 * enrolment limit), `topic` (the one bundle id the APNs key serves) and `widgets` (true once that key serves the
 * widgets' topic too).
 */
export async function handle(request, deps) {
  try {
    return await answer(request, deps);
  } catch {
    return internalError();
  }
}
