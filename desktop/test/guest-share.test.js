import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import { MAX_SHARE_TITLE, MAX_SHARE_URL, SHARE_ARGUMENT, SHARE_CHANNEL, shareRequest } from "../src/guest-share.js";

const require = createRequire(import.meta.url);
const preload = require("../src/guest-share-preload.cjs");
const PRODUCT = "http://127.0.0.1:8737";

test("a share request is exactly a public HTTPS address and an optional short title", () => {
  assert.equal(shareRequest({ url: "https://shop.example/a" }, PRODUCT), "https://shop.example/a");
  assert.equal(shareRequest({ url: "https://shop.example/a", title: "A" }, PRODUCT), "https://shop.example/a");
  const long = "https://shop.example/" + "a".repeat(MAX_SHARE_URL);
  for (const payload of [undefined, null, 1, "https://shop.example/", [], {}, { url: null }, { title: "A" },
    { url: "http://shop.example/" }, { url: "HTTP://shop.example/" }, { url: "javascript:alert(1)" },
    { url: "file:///etc/hosts" }, { url: "data:,x" }, { url: "blob:https://shop.example/x" },
    { url: "https://u:p@shop.example/" }, { url: "https://10.0.0.1/" }, { url: "https://[::1]/" },
    { url: "https://router.lan/" }, { url: "https://box.ts.net/" }, { url: "https://shop.example:444/" },
    { url: PRODUCT + "/" }, { url: long }, { url: "https://shop.example/\n" },
    { url: "https://shop.example/", title: "t".repeat(MAX_SHARE_TITLE + 1) },
    { url: "https://shop.example/", title: "a b" }, { url: "https://shop.example/", title: {} },
    { url: "https://shop.example/", files: [] }, { url: "https://shop.example/", text: "x" },
    Object.assign(Object.create(null), { url: "https://shop.example/" }), new (class { url = "https://shop.example/"; })()])
    assert.equal(shareRequest(payload, PRODUCT), null, JSON.stringify(payload) ?? String(payload));
});

test("the preload and main agree on the channel and the argument", () => {
  assert.equal(preload.CHANNEL, SHARE_CHANNEL);
  assert.equal(preload.ARGUMENT, SHARE_ARGUMENT);
  // Only the address and a short title leave the page; nothing else it hands over.
  assert.deepEqual(preload.outgoing({ url: "https://a.example/", title: "A", text: "x", files: [1] }), { url: "https://a.example/", title: "A" });
  assert.deepEqual(preload.outgoing({ url: "https://a.example/", title: "t".repeat(301) }), { url: "https://a.example/" });
  assert.equal(preload.outgoing({ url: "u".repeat(2049) }), null);
  assert.equal(preload.outgoing(null), null);
  const source = readFileSync(new URL("../src/guest-share-preload.cjs", import.meta.url), "utf8");
  assert.doesNotMatch(source, /exposeInMainWorld|\.send\(|sendSync|sendToHost|postMessage|webFrame/);
  assert.equal(source.match(/ipcRenderer\.invoke\(/g).length, 1);
});

/** installShare in a fake page: `answer` is what main says; returns the page's navigator and what was sent. */
function page({ answer = "shared", active = true, top = true, share } = {}) {
  const sent = [];
  const nav = { userActivation: { isActive: active } };
  if (share) nav.share = share;
  const saved = { navigator: globalThis.navigator, top: globalThis.top, self: globalThis.self };
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: nav });
  globalThis.self = globalThis;
  globalThis.top = top ? globalThis : {};
  // The page's address stays: the shim reads it when the page calls.
  globalThis.location = { href: "https://shop.example/story/1" };
  try {
    preload.installShare((payload) => { sent.push(payload); return typeof answer === "function" ? answer() : Promise.resolve(answer); });
  } finally {
    Object.defineProperty(globalThis, "navigator", { configurable: true, value: saved.navigator });
    if (saved.top === undefined) delete globalThis.top; else globalThis.top = saved.top;
    if (saved.self === undefined) delete globalThis.self; else globalThis.self = saved.self;
  }
  return { nav, sent };
}

test("navigator.share in a tab: resolves when the menu was shown, rejects like Web Share otherwise", async () => {
  const { nav, sent } = page();
  assert.equal(nav.canShare({ url: "/story/1", title: "S" }), true);
  assert.equal(nav.canShare({ files: [{}], url: "https://shop.example/" }), false);
  assert.equal(nav.canShare({ title: "no address" }), false);
  assert.equal(nav.canShare({ url: "http://shop.example/" }), false);
  await nav.share({ url: "/story/1", title: "S", text: "not sent" });
  assert.deepEqual(sent, [{ url: "https://shop.example/story/1", title: "S" }]);
  await assert.rejects(nav.share({ url: "mailto:a@b.example" }), TypeError);
  await assert.rejects(nav.share({ url: "https://shop.example/", files: [{}] }), TypeError);
  assert.equal(sent.length, 1);

  const refused = page({ answer: "refused" });
  await assert.rejects(refused.nav.share({ url: "https://shop.example/" }), { name: "NotAllowedError" });
  const broken = page({ answer: () => Promise.reject(new Error("no handler")) });
  await assert.rejects(broken.nav.share({ url: "https://shop.example/" }), { name: "NotAllowedError" });
  const idle = page({ active: false });
  await assert.rejects(idle.nav.share({ url: "https://shop.example/" }), { name: "NotAllowedError" });
  assert.deepEqual(idle.sent, []);

  let open;
  const slow = page({ answer: () => new Promise((resolve) => { open = resolve; }) });
  const first = slow.nav.share({ url: "https://shop.example/" });
  await assert.rejects(slow.nav.share({ url: "https://shop.example/" }), { name: "InvalidStateError" });
  open("shared");
  await first;
  const second = slow.nav.share({ url: "https://shop.example/" });
  open("shared");
  await second;
  assert.equal(slow.sent.length, 2);
});

test("the shim stays out of embeds and never replaces a real Web Share", () => {
  assert.equal(page({ top: false }).nav.share, undefined);
  const real = () => Promise.resolve();
  assert.equal(page({ share: real }).nav.share, real);
});
