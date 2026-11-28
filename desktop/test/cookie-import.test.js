import assert from "node:assert/strict";
import test from "node:test";
import { BridgeError } from "../src/browser-agent.js";
import {
  AGENTS_ACT, ALWAYS_ALLOW, COOKIE_AGENT, COOLDOWN_MS, GRANT_MS, askConsent, consentDialog, cookieDetails, createCookieImport, inSites,
  websiteCookies, withCookieImport,
} from "../src/cookie-import.js";
import { BROWSER_PARTITION } from "../src/mini-browser.js";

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

const SITES = [{ site: "example.org", cookies: 2, kind: null }];
const consent = (purpose, sites = SITES) => ({ command: "cookies_consent", agent: PERSON,
  args: { purpose, profile: "Default", sites, seconds: 100 } });
let tokens = 0;
const madeToken = () => `${String(++tokens).padStart(3, "0")}${"g".repeat(40)}`;

/** An engine whose dialog answers `allow` and records what it showed. */
function engine({ allow = true, cookies = store(), clock = { now: 1000 } } = {}) {
  const asked = [];
  const made = createCookieImport({ cookies: () => cookies, now: () => clock.now, token: madeToken,
    ask: async (options, seconds) => { asked.push({ options, seconds }); return allow; } });
  return { made, asked, cookies, clock };
}

test("cookies go into the website partition only under the dialog's grant; values are never answered", async () => {
  const { made, asked, cookies } = engine();
  const { grant, allowed } = await made.handle(consent("import"));
  assert.equal(allowed, true);
  assert.equal(asked.length, 1);
  const answer = await made.handle({ command: "cookies_set", agent: PERSON,
    args: { grant, cookies: [HOST_ONLY, { ...DOMAIN, name: "refused" }, { ...HOST_ONLY, url: "ftp://x/" }, DOMAIN] } });
  assert.deepEqual(answer, { set: 2, failed: [1, 2] });
  assert.equal(JSON.stringify(answer).includes(SECRET), false);
  assert.equal(cookies.kept.get("https://mail.example.org/|sid").value, SECRET);
  assert.deepEqual(await made.handle({ command: "cookies_probe", agent: PERSON, args: {} }), {});
  for (const args of [{ grant }, { grant, cookies: [] }, { grant, cookies: "x" }, { grant, cookies: [HOST_ONLY], more: 1 }]) {
    await assert.rejects(made.handle({ command: "cookies_set", agent: PERSON, args }), BridgeError);
  }
  await made.handle({ command: "cookies_end", agent: PERSON, args: { grant } });
  await assert.rejects(made.handle({ command: "cookies_set", agent: PERSON, args: { grant, cookies: [DOMAIN] } }),
    /no grant/, "a grant is one-time: ended with its hand-over");
  const removal = await made.handle(consent("remove"));
  assert.deepEqual(await made.handle({ command: "cookies_remove", agent: PERSON,
    args: { grant: removal.grant, cookies: [{ url: "https://mail.example.org/", name: "sid" }] } }), { removed: 1 });
  assert.equal(cookies.kept.has("https://mail.example.org/|sid"), false);
  await assert.rejects(made.handle({ command: "cookies_remove", agent: PERSON,
    args: { grant: removal.grant, cookies: [{ url: "https://example.org/", name: "n", value: "v" }] } }), BridgeError);
});

test("a forged hand-over without the person's click is refused, whatever it carries", async () => {
  const { made, cookies } = engine();
  const forged = "f".repeat(43);
  for (const args of [{ cookies: [HOST_ONLY] }, { grant: forged, cookies: [HOST_ONLY] }, { grant: "", cookies: [HOST_ONLY] }]) {
    await assert.rejects(made.handle({ command: "cookies_set", agent: PERSON, args }), BridgeError);
    await assert.rejects(made.handle({ command: "cookies_remove", agent: PERSON,
      args: { ...args, cookies: [{ url: "https://mail.example.org/", name: "sid" }] } }), BridgeError);
  }
  assert.deepEqual(cookies.calls, []);
  const { grant } = await made.handle(consent("import"));
  // The grant is bound to its sites and its purpose.
  await assert.rejects(made.handle({ command: "cookies_set", agent: PERSON,
    args: { grant, cookies: [{ ...HOST_ONLY, url: "https://www.mybank.de/" }] } }), /outside the grant/);
  await assert.rejects(made.handle({ command: "cookies_set", agent: PERSON,
    args: { grant, cookies: [{ ...DOMAIN, url: "http://example.org.evil.test/", domain: ".example.org.evil.test" }] } }), /outside/);
  await assert.rejects(made.handle({ command: "cookies_remove", agent: PERSON,
    args: { grant, cookies: [{ url: "https://mail.example.org/", name: "sid" }] } }), /no grant/);
  assert.deepEqual(cookies.calls, []);
});

test("no click, a closed dialog or an expired grant imports nothing; each hand-over asks again", async () => {
  const declined = engine({ allow: false });
  assert.deepEqual(await declined.made.handle(consent("import")), { allowed: false });
  const { made, asked, clock } = engine();
  const first = await made.handle(consent("import"));
  const second = await made.handle(consent("import"));
  assert.equal(asked.length, 2);
  assert.notEqual(first.grant, second.grant);
  await assert.rejects(made.handle({ command: "cookies_set", agent: PERSON, args: { grant: first.grant, cookies: [DOMAIN] } }),
    /no grant/, "a new question ends the earlier grant");
  clock.now += GRANT_MS;
  await assert.rejects(made.handle({ command: "cookies_set", agent: PERSON, args: { grant: second.grant, cookies: [DOMAIN] } }),
    /no grant/);
  for (const args of [{}, { purpose: "import", sites: [], seconds: 100 }, { purpose: "steal", sites: SITES, seconds: 100 },
    { purpose: "import", sites: SITES, seconds: 1000 }, { purpose: "import", sites: [{ site: "a b", cookies: 1, kind: null }], seconds: 9 }]) {
    await assert.rejects(made.handle({ command: "cookies_consent", agent: PERSON, args }), BridgeError);
  }
});

test("the native dialog names the sites, the sensitive kinds, that agents act as the person, and Always Allow", () => {
  const options = consentDialog({ purpose: "import", profile: "Default",
    sites: [{ site: "example.org", cookies: 3, kind: null }, { site: "mybank.de", cookies: 1, kind: "money" }] });
  assert.match(options.detail, /example\.org: 3 cookies/);
  assert.match(options.detail, /mybank\.de: 1 cookie \(bank or payments\)/);
  assert.ok(options.detail.includes(AGENTS_ACT));
  assert.ok(options.detail.includes(ALWAYS_ALLOW));
  assert.equal(AGENTS_ACT, "Heinzels and other agents that use the built-in browser can then act as you on these sites.");
  assert.deepEqual([options.buttons, options.defaultId, options.cancelId], [["Cancel", "Import"], 0, 0]);
  const removal = consentDialog({ purpose: "remove", profile: null, sites: [{ site: "example.org", cookies: 3, kind: null }] });
  assert.deepEqual(removal.buttons, ["Cancel", "Remove"]);
  assert.match(removal.detail, /signed out/);
});

test("the dialog counts only the second button, in time", async () => {
  const shown = [];
  const fake = (response, wait = 0) => ({ showMessageBox: (...args) => { shown.push(args); return new Promise((done) => setTimeout(() => done({ response }), wait)); } });
  const app = { focus: () => {} };
  assert.equal(await askConsent({ app, dialog: fake(1), window: null, options: { buttons: [] }, seconds: 5 }), true);
  assert.equal(await askConsent({ app, dialog: fake(0), window: null, options: { buttons: [] }, seconds: 5 }), false);
  assert.equal(await askConsent({ app, dialog: fake(1, 30), window: null, options: { buttons: [] }, seconds: 0.001 }), false);
  assert.equal(await askConsent({ app, dialog: { showMessageBox: () => Promise.reject(new Error("x")) }, window: null, options: {}, seconds: 5 }), false);
  assert.ok(shown.every((args) => args.at(-1).signal instanceof AbortSignal));
});

test("cookies go to the built-in browser's partition, never the default session", () => {
  const asked = [];
  const session = { fromPartition: (name) => { asked.push(name); return { cookies: "website" }; }, defaultSession: { cookies: "product" } };
  assert.equal(websiteCookies(session), "website");
  assert.deepEqual(asked, [BROWSER_PARTITION]);
  assert.equal(BROWSER_PARTITION, "persist:hz-browser");
  assert.equal(inSites(".mail.example.org", ["example.org"]), true);
  assert.equal(inSites("badexample.org", ["example.org"]), false);
});

test("only the person's import may set cookies, and the person drives no tab", async () => {
  const handled = [];
  const engine = withCookieImport({ handle: (call) => { handled.push(call.command); return {}; } },
    createCookieImport({ cookies: () => store(), ask: async () => true }));
  for (const agent of [{ id: "heinzel:chat-1", name: "Ada", kind: "heinzel" }, { id: "external:local", name: "x", kind: "external" },
    { id: "person:other", name: "x", kind: "person" }]) {
    assert.throws(() => engine.handle({ command: "cookies_set", agent, args: { cookies: [HOST_ONLY] } }), BridgeError);
  }
  assert.throws(() => engine.handle({ command: "open", agent: PERSON, args: {} }), BridgeError);
  engine.handle({ command: "tabs", agent: { id: "heinzel:chat-1", name: "Ada", kind: "heinzel" }, args: {} });
  assert.deepEqual(handled, ["tabs"]);
});

test("the main process wires the import to the website partition and the native dialog", async () => {
  const { readFile } = await import("node:fs/promises");
  const source = await readFile(new URL("../src/main-services.js", import.meta.url), "utf8");
  assert.match(source, /cookies: \(\) => websiteCookies\(session\)/);
  assert.match(source, /return askConsent\(\{ app, dialog, window, options, seconds \}\)/);
  assert.doesNotMatch(source, /defaultSession\.cookies/);
});

test("one dialog lists every site it grants, sensitive ones first; more than one dialog shows is refused", async () => {
  const harmless = Array.from({ length: 24 }, (_, index) => ({ site: `site${index}.example`, cookies: 1, kind: null }));
  const { made, asked } = engine();
  const { grant } = await made.handle(consent("import", [...harmless, { site: "mybank.de", cookies: 1, kind: "money" }]));
  const [{ options }] = asked;
  const lines = options.detail.split("\n");
  assert.equal(lines[1], "mybank.de: 1 cookie (bank or payments)", "the sensitive site comes first");
  for (const { site } of harmless) assert.ok(options.detail.includes(`${site}: 1 cookie`));
  assert.doesNotMatch(options.detail, /more$/m);
  assert.equal((await made.handle({ command: "cookies_set", agent: PERSON,
    args: { grant, cookies: [{ ...HOST_ONLY, url: "https://www.mybank.de/" }] } })).set, 1);
  // A 26th site, whatever its kind, is never granted unseen: the whole question is refused.
  const hidden = [...harmless, { site: "other.example", cookies: 1, kind: null }, { site: "mybank.de", cookies: 1, kind: null }];
  await assert.rejects(made.handle(consent("import", hidden)), /Invalid cookie consent/);
  assert.equal(asked.length, 1);
});

test("a public suffix or a site named twice is no site to grant", async () => {
  const { made, asked } = engine();
  for (const site of ["com", "co.uk", "com.au", "gov.gh", "co.ke", "a..b"]) {
    await assert.rejects(made.handle(consent("import", [{ site, cookies: 1, kind: null }])), /Invalid cookie consent/, site);
  }
  await assert.rejects(made.handle(consent("import", [SITES[0], SITES[0]])), /Invalid cookie consent/);
  assert.equal(asked.length, 0);
  await made.handle(consent("import", [{ site: "localhost", cookies: 1, kind: null }]));
  await made.handle(consent("import", [{ site: "example.co.uk", cookies: 1, kind: null }]));
  assert.equal(asked.length, 2);
});

test("after a Cancel or an unanswered dialog the app asks again only after a pause", async () => {
  const clock = { now: 1000 };
  const declined = engine({ allow: false, clock });
  assert.deepEqual(await declined.made.handle(consent("import")), { allowed: false });
  await assert.rejects(declined.made.handle(consent("import")), /again in a few seconds/);
  assert.equal(declined.asked.length, 1);
  clock.now += COOLDOWN_MS;
  assert.deepEqual(await declined.made.handle(consent("import")), { allowed: false });
  assert.equal(declined.asked.length, 2);
});
