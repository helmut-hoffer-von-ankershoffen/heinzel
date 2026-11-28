import assert from "node:assert/strict";
import test from "node:test";
import { BridgeError } from "../src/browser-agent.js";
import { COOKIE_AGENT, cookieDetails, createCookieImport, withCookieImport } from "../src/cookie-import.js";

const PERSON = { id: COOKIE_AGENT, name: "cookie-import", kind: "person" };
const SECRET = "made-up-session-value";
const HOST_ONLY = { url: "https://mail.example.org/", name: "sid", value: SECRET, path: "/", secure: true, httpOnly: true,
  sameSite: "lax", expirationDate: 1802592000 };
const DOMAIN = { url: "http://example.org/", name: "pref", value: "p", path: "/", secure: false, httpOnly: false,
  sameSite: "unspecified", domain: ".example.org" };

function store() {
  const kept = new Map();
  const calls = [];
  return {
    kept, calls,
    async set(details) { calls.push(["set", details.name]); if (details.name === "refused") throw new Error("no"); kept.set(`${details.url}|${details.name}`, details); },
    async remove(url, name) { calls.push(["remove", name]); kept.delete(`${url}|${name}`); },
  };
}

test("a handed-over cookie keeps exactly its attributes; host-only stays without a domain", () => {
  assert.deepEqual(cookieDetails(HOST_ONLY), HOST_ONLY);
  assert.deepEqual(cookieDetails(DOMAIN), DOMAIN);
  assert.equal("domain" in cookieDetails(HOST_ONLY), false);
  const session = { ...DOMAIN };
  assert.equal("expirationDate" in cookieDetails(session), false);
});

test("a cookie of the wrong shape, scheme or domain is refused", () => {
  for (const bad of [
    { ...HOST_ONLY, extra: 1 },
    { ...HOST_ONLY, url: "javascript:alert(1)" },
    { ...HOST_ONLY, url: "https://mail.example.org" },
    { ...HOST_ONLY, secure: false },
    { ...HOST_ONLY, sameSite: "none" },
    { ...HOST_ONLY, name: "" },
    { ...HOST_ONLY, value: "a\nb" },
    { ...HOST_ONLY, expirationDate: "soon" },
    { ...DOMAIN, domain: ".other.example" },
    { ...DOMAIN, domain: "example.org" },
    { ...HOST_ONLY, path: "relative" },
  ]) assert.equal(cookieDetails(bad), null, JSON.stringify(bad));
});

test("cookies go into the website partition; a refused one is named by index, values are never answered", async () => {
  const cookies = store();
  const engine = createCookieImport({ cookies: () => cookies });
  const answer = await engine.handle({ command: "cookies_set", agent: PERSON,
    args: { cookies: [HOST_ONLY, { ...DOMAIN, name: "refused" }, { ...HOST_ONLY, url: "ftp://x/" }, DOMAIN] } });
  assert.deepEqual(answer, { set: 2, failed: [1, 2] });
  assert.equal(JSON.stringify(answer).includes(SECRET), false);
  assert.equal(cookies.kept.get("https://mail.example.org/|sid").value, SECRET);
  assert.deepEqual(await engine.handle({ command: "cookies_remove", agent: PERSON,
    args: { cookies: [{ url: "https://mail.example.org/", name: "sid" }] } }), { removed: 1 });
  assert.equal(cookies.kept.has("https://mail.example.org/|sid"), false);
  assert.deepEqual(await engine.handle({ command: "cookies_probe", agent: PERSON, args: {} }), {});
  for (const args of [{}, { cookies: [] }, { cookies: "x" }, { cookies: [HOST_ONLY], more: 1 }]) {
    await assert.rejects(engine.handle({ command: "cookies_set", agent: PERSON, args }), BridgeError);
  }
  await assert.rejects(engine.handle({ command: "cookies_remove", agent: PERSON,
    args: { cookies: [{ url: "https://example.org/", name: "n", value: "v" }] } }), BridgeError);
});

test("only the person's import may set cookies, and the person drives no tab", async () => {
  const handled = [];
  const engine = withCookieImport({ handle: (call) => { handled.push(call.command); return {}; } },
    createCookieImport({ cookies: () => store() }));
  for (const agent of [{ id: "heinzel:chat-1", name: "Ada", kind: "heinzel" }, { id: "external:local", name: "x", kind: "external" },
    { id: "person:other", name: "x", kind: "person" }]) {
    assert.throws(() => engine.handle({ command: "cookies_set", agent, args: { cookies: [HOST_ONLY] } }), BridgeError);
  }
  assert.throws(() => engine.handle({ command: "open", agent: PERSON, args: {} }), BridgeError);
  engine.handle({ command: "tabs", agent: { id: "heinzel:chat-1", name: "Ada", kind: "heinzel" }, args: {} });
  assert.deepEqual(handled, ["tabs"]);
});
