import assert from "node:assert/strict";
import test from "node:test";
import { BridgeError } from "../src/browser-agent.js";
import {
  COOKIE_AGENT, COOLDOWN_MS, GRANT_MS, ONLY_MAC_APP, askConsent, consentDialog, createCookieImport, inSites, websiteCookies,
  withCookieImport,
} from "../src/cookie-import.js";
import { BROWSER_PARTITION } from "../src/mini-browser.js";

const PERSON = { id: COOKIE_AGENT, name: "cookie-import", kind: "person" };
const VALUE = { url: "https://mail.example.org/", name: "sid", value: "made-up", path: "/", secure: true, httpOnly: true, sameSite: "lax" };
const SID = { url: "https://mail.example.org/", name: "sid" };
const PREF = { url: "http://example.org/", name: "pref" };

function store() {
  const kept = new Set([SID, PREF].map(({ url, name }) => `${url}|${name}`));
  const calls = [];
  return {
    kept, calls,
    async set(details) { calls.push(["set", details.name]); },
    async remove(url, name) { calls.push(["remove", name]); kept.delete(`${url}|${name}`); },
  };
}

const SITES = [{ site: "example.org", cookies: 2, kind: null }];
const consent = (sites = SITES) => ({ command: "cookies_consent", agent: PERSON, args: { purpose: "remove", sites, seconds: 100 } });
const remove = (grant, cookies) => ({ command: "cookies_remove", agent: PERSON, args: { grant, cookies } });
let tokens = 0;
const madeToken = () => `${String(++tokens).padStart(3, "0")}${"g".repeat(40)}`;

/** An engine whose dialog answers `allow` and records what it showed. */
function engine({ allow = true, cookies = store(), clock = { now: 1000 } } = {}) {
  const asked = [];
  const made = createCookieImport({ cookies: () => cookies, now: () => clock.now, token: madeToken,
    ask: async (options, seconds) => { asked.push({ options, seconds }); return allow; } });
  return { made, asked, cookies, clock };
}

test("nothing is imported here, and no cookie value is taken, whoever asks and whatever the person clicked", async () => {
  const { made, asked, cookies } = engine();
  await assert.rejects(made.handle({ command: "cookies_consent", agent: PERSON,
    args: { purpose: "import", profile: "Default", sites: SITES, seconds: 100 } }), new RegExp(ONLY_MAC_APP));
  assert.equal(asked.length, 0, "the person is not asked for an import this app does not do");
  const { grant } = await made.handle(consent());
  for (const args of [{ grant, cookies: [VALUE] }, { cookies: [VALUE] }, {}]) {
    await assert.rejects(made.handle({ command: "cookies_set", agent: PERSON, args }), new RegExp(ONLY_MAC_APP));
  }
  await assert.rejects(made.handle(remove(grant, [VALUE])), BridgeError);
  assert.deepEqual(cookies.calls, []);
});

test("a removal takes only the named cookies of the sites the dialog showed, once", async () => {
  const { made, asked, cookies } = engine();
  assert.deepEqual(await made.handle({ command: "cookies_probe", agent: PERSON, args: {} }), {});
  const { grant, allowed } = await made.handle(consent());
  assert.deepEqual([allowed, asked.length], [true, 1]);
  await assert.rejects(made.handle(remove(grant, [{ ...SID, url: "https://www.mybank.de/" }])), /outside the grant/);
  await assert.rejects(made.handle(remove(grant, [{ ...PREF, url: "http://example.org.evil.test/" }])), /outside/);
  for (const args of [{ grant }, { grant, cookies: [] }, { grant, cookies: "x" }, { grant, cookies: [SID], more: 1 }]) {
    await assert.rejects(made.handle({ command: "cookies_remove", agent: PERSON, args }), BridgeError);
  }
  assert.deepEqual(await made.handle(remove(grant, [SID])), { removed: 1 });
  assert.deepEqual([...cookies.kept], ["http://example.org/|pref"]);
  await made.handle({ command: "cookies_end", agent: PERSON, args: { grant } });
  await assert.rejects(made.handle(remove(grant, [PREF])), /no grant/, "a grant is one-time: ended with its hand-over");
});

test("a removal without the person's click is refused, whatever it carries", async () => {
  const { made, cookies } = engine();
  for (const args of [{ cookies: [SID] }, { grant: "f".repeat(43), cookies: [SID] }, { grant: "", cookies: [SID] }]) {
    await assert.rejects(made.handle({ command: "cookies_remove", agent: PERSON, args }), BridgeError);
  }
  assert.deepEqual(cookies.calls, []);
});

test("no click, a closed dialog or an expired grant removes nothing; each removal asks again", async () => {
  const declined = engine({ allow: false });
  assert.deepEqual(await declined.made.handle(consent()), { allowed: false });
  const { made, asked, clock } = engine();
  const first = await made.handle(consent());
  const second = await made.handle(consent());
  assert.equal(asked.length, 2);
  assert.notEqual(first.grant, second.grant);
  await assert.rejects(made.handle(remove(first.grant, [PREF])), /no grant/, "a new question ends the earlier grant");
  clock.now += GRANT_MS;
  await assert.rejects(made.handle(remove(second.grant, [PREF])), /no grant/);
  for (const args of [{}, { purpose: "remove", sites: [], seconds: 100 }, { purpose: "steal", sites: SITES, seconds: 100 },
    { purpose: "remove", profile: "Default", sites: SITES, seconds: 100 },
    { purpose: "remove", sites: SITES, seconds: 1000 }, { purpose: "remove", sites: [{ site: "a b", cookies: 1, kind: null }], seconds: 9 }]) {
    await assert.rejects(made.handle({ command: "cookies_consent", agent: PERSON, args }), BridgeError);
  }
});

test("the native dialog names the sites, the sensitive kinds and what a removal means", () => {
  const options = consentDialog({ sites: [{ site: "example.org", cookies: 3, kind: null }, { site: "mybank.de", cookies: 1, kind: "money" }] });
  assert.match(options.detail, /example\.org: 3 cookies/);
  assert.match(options.detail, /mybank\.de: 1 cookie \(bank or payments\)/);
  assert.match(options.detail, /signed out/);
  assert.deepEqual([options.buttons, options.defaultId, options.cancelId], [["Cancel", "Remove"], 0, 0]);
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

test("only the person may remove cookies, and the person drives no tab", async () => {
  const handled = [];
  const engine = withCookieImport({ handle: (call) => { handled.push(call.command); return {}; } },
    createCookieImport({ cookies: () => store(), ask: async () => true }));
  for (const agent of [{ id: "heinzel:chat-1", name: "Ada", kind: "heinzel" }, { id: "external:local", name: "x", kind: "external" },
    { id: "person:other", name: "x", kind: "person" }]) {
    assert.throws(() => engine.handle({ command: "cookies_remove", agent, args: { cookies: [SID] } }), BridgeError);
  }
  assert.throws(() => engine.handle({ command: "open", agent: PERSON, args: {} }), BridgeError);
  engine.handle({ command: "tabs", agent: { id: "heinzel:chat-1", name: "Ada", kind: "heinzel" }, args: {} });
  assert.deepEqual(handled, ["tabs"]);
});

test("the main process wires the removal to the website partition and the native dialog", async () => {
  const { readFile } = await import("node:fs/promises");
  const source = await readFile(new URL("../src/main-services.js", import.meta.url), "utf8");
  assert.match(source, /cookies: \(\) => websiteCookies\(session\)/);
  assert.match(source, /return askConsent\(\{ app, dialog, window, options, seconds \}\)/);
  assert.doesNotMatch(source, /defaultSession\.cookies/);
});

test("one dialog lists every site it grants, sensitive ones first; more than one dialog shows is refused", async () => {
  const harmless = Array.from({ length: 24 }, (_, index) => ({ site: `site${index}.example`, cookies: 1, kind: null }));
  const { made, asked } = engine();
  const { grant } = await made.handle(consent([...harmless, { site: "mybank.de", cookies: 1, kind: "money" }]));
  const [{ options }] = asked;
  const lines = options.detail.split("\n");
  assert.equal(lines[1], "mybank.de: 1 cookie (bank or payments)", "the sensitive site comes first");
  for (const { site } of harmless) assert.ok(options.detail.includes(`${site}: 1 cookie`));
  assert.doesNotMatch(options.detail, /more$/m);
  assert.equal((await made.handle(remove(grant, [{ ...SID, url: "https://www.mybank.de/" }]))).removed, 1);
  // A 26th site, whatever its kind, is never granted unseen: the whole question is refused.
  const hidden = [...harmless, { site: "other.example", cookies: 1, kind: null }, { site: "mybank.de", cookies: 1, kind: null }];
  await assert.rejects(made.handle(consent(hidden)), /Invalid cookie consent/);
  assert.equal(asked.length, 1);
});

test("a public suffix or a site named twice is no site to grant", async () => {
  const { made, asked } = engine();
  for (const site of ["com", "co.uk", "com.au", "gov.gh", "co.ke", "a..b"]) {
    await assert.rejects(made.handle(consent([{ site, cookies: 1, kind: null }])), /Invalid cookie consent/, site);
  }
  await assert.rejects(made.handle(consent([SITES[0], SITES[0]])), /Invalid cookie consent/);
  assert.equal(asked.length, 0);
  await made.handle(consent([{ site: "localhost", cookies: 1, kind: null }]));
  await made.handle(consent([{ site: "example.co.uk", cookies: 1, kind: null }]));
  assert.equal(asked.length, 2);
});

test("after a Cancel or an unanswered dialog the app asks again only after a pause", async () => {
  const clock = { now: 1000 };
  const declined = engine({ allow: false, clock });
  assert.deepEqual(await declined.made.handle(consent()), { allowed: false });
  await assert.rejects(declined.made.handle(consent()), /again in a few seconds/);
  assert.equal(declined.asked.length, 1);
  clock.now += COOLDOWN_MS;
  assert.deepEqual(await declined.made.handle(consent()), { allowed: false });
  assert.equal(declined.asked.length, 2);
});
