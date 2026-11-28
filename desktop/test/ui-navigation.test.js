import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import test from "node:test";
import {
  authenticatedUiUrl, classifyUiLink, createExternalOpener, createUserActivation, guardUiNavigation, isOwnedUiNavigation, openProductUi, openUiLinkExternally,
} from "../src/ui-navigation.js";

const connection = Object.freeze({ origin: "http://127.0.0.1:30123", token: "synthetic_native_ui_test_token_1234567890" });

test("quit during asynchronous session setup destroys the window before navigation", async () => {
  let stopping = false, destroyed = false, prepared = false;
  await assert.rejects(openProductUi({
    connection, lifecycle: async () => {}, cancelled: () => stopping,
    createWindow: async () => {
      stopping = true;
      return { isDestroyed: () => destroyed, destroy: () => { destroyed = true; } };
    },
    prepareWindow: () => { prepared = true; },
  }), /cancelled/);
  assert.equal(destroyed, true);
  assert.equal(prepared, false);
});

test("the product UI receives only the owned loopback fragment authentication", () => {
  const url = new URL(authenticatedUiUrl(connection));
  assert.equal(url.origin, connection.origin);
  assert.equal(url.pathname, "/");
  assert.equal(url.search, "");
  assert.equal(url.hash, `#token=${connection.token}`);
  for (const bad of [
    { ...connection, origin: "https://127.0.0.1:30123" },
    { ...connection, origin: "http://localhost:30123" },
    { ...connection, origin: "http://127.0.0.1:30123/path" },
    { ...connection, token: "short" },
    { ...connection, token: `${connection.token}&extra=value` },
  ]) assert.throws(() => authenticatedUiUrl(bad));
});

test("same-origin routes and reload work; credentials, other ports and schemes are denied", () => {
  for (const path of ["/", "/heinzel", "/?panel=chat", "/contracts/sample#section"])
    assert.equal(isOwnedUiNavigation(`${connection.origin}${path}`, connection), true);
  for (const url of [
    "https://example.com/", "http://127.0.0.1:30124/", "http://localhost:30123/",
    "http://user:pass@127.0.0.1:30123/", "data:text/html,anything", "file:///tmp/ui.html",
    "javascript:alert(1)", "http://127.0.0.1:30123.example.com/", "not a URL",
  ]) assert.equal(isOwnedUiNavigation(url, connection), false);
});

const APP = [`${connection.origin}/`, `${connection.origin}/settings?x=1`, `${connection.origin}/#help`];
const EXTERNAL = [
  ["https://heinzel.team/docs", "https://heinzel.team/docs"],
  ["http://example.com/a?b=c#d", "http://example.com/a?b=c#d"],
  ["HTTPS://Example.COM/Learn", "https://example.com/Learn"],
  ["https://box.tail1234.ts.net/admin", "https://box.tail1234.ts.net/admin"],
  ["https://8.8.8.8/", "https://8.8.8.8/"],
  ["https://[2606:4700::1111]/", "https://[2606:4700::1111]/"],
  ["mailto:helmut@heinzel.team", "mailto:helmut@heinzel.team"],
  ["mailto:helmut@heinzel.team?subject=Hello%20there", "mailto:helmut@heinzel.team?subject=Hello%20there"],
  ["mailto:a@example.com,b@example.com?cc=c@example.com&subject=Hi&body=Text",
    "mailto:a@example.com,b@example.com?cc=c%40example.com&subject=Hi&body=Text"],
  ["mailto:a@example.com?subject=Hi&attach=/etc/passwd&x-mailer=1", "mailto:a@example.com?subject=Hi"],
];
const DENIED = [
  // schemes
  "javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)", "data:text/html,x", "file:///etc/passwd",
  "blob:https://a.example/x", "vbscript:x", "ftp://example.com/", "x-apple.systempreferences:com.apple.preference",
  "ms-settings:", "smb://host/share", "about:blank", "chrome://settings", "devtools://devtools", "ws://example.com/",
  // credentials and garbage
  "https://user:pw@example.com/", "https://user@example.com/", "not a URL", "", "/relative", "https://exa\nmple.com/",
  `https://example.com/${"a".repeat(9000)}`, undefined, null, 42,
  // loopback and local names
  "http://127.0.0.1:30124/", "http://127.255.255.254/", "http://127.1/", "http://0x7f000001/", "http://2130706433/",
  "http://0177.0.0.1/", "http://localhost:8080/", "http://localhost./", "http://LOCALHOST../", "http://app.localhost/",
  "http://app.localhost./", "http://printer.local/", "http://db.internal/", "http://nas.lan/", "http://router.home.arpa/",
  "http://intranet/", "http://intranet./",
  // IPv4 ranges
  "http://0.0.0.0/", "http://0.1.2.3/", "http://10.0.0.1/", "http://172.16.0.1/", "http://172.31.255.255/",
  "http://192.168.1.1/", "http://169.254.169.254/latest/meta-data/", "http://100.64.0.1/", "http://100.101.102.103/",
  "http://100.127.255.255/", "http://224.0.0.1/", "http://255.255.255.255/",
  // IPv6
  "http://[::1]:30123/", "http://[::]/", "http://[0:0:0:0:0:0:0:1]/", "http://[::ffff:127.0.0.1]/", "http://[::ffff:7f00:1]/",
  "http://[::ffff:10.0.0.1]/", "http://[::127.0.0.1]/", "http://[fe80::1]/", "http://[febf::1]/", "http://[fc00::1]/",
  "http://[fd7a:115c:a1e0::1]/", "http://[ff02::1]/", "http://[64:ff9b::7f00:1]/", "http://[2002:7f00:1::]/",
  "http://[2001::1]/", "http://[2001:db8::1]/",
  // mailto
  "mailto:", "mailto:?subject=x", "mailto:not-an-address", "mailto:a@example.com?body=line%0Abreak",
  "mailto:a@example.com?subject=%00", "mailto:a@example.com?subject=a&subject=b", "mailto:a@example.com?cc=evil",
  "mailto:a@example.com?subject=x?y", `mailto:a@example.com?body=${"a".repeat(2001)}`, "mailto:a%0A@example.com",
];

test("link classifier: app routes stay, public http(s) and plain mailto go out normalised", () => {
  for (const url of APP) assert.deepEqual(classifyUiLink(url, connection), { kind: "app" }, url);
  for (const [input, href] of EXTERNAL)
    assert.deepEqual(classifyUiLink(input, connection), { kind: "external", url: href }, input);
});

test("link classifier denies every scheme, credential, local host and unsafe mailto case", () => {
  for (const url of DENIED) assert.equal(classifyUiLink(url, connection).kind, "deny", String(url).slice(0, 60));
});

test("external opening passes only the normalised href to openExternal and logs its failure", async () => {
  const opened = [];
  assert.equal(openUiLinkExternally("https://example.com/x y", connection, (url) => { opened.push(url); }), true);
  assert.equal(openUiLinkExternally("javascript:alert(1)", connection, (url) => { opened.push(url); }), false);
  assert.equal(openUiLinkExternally(`${connection.origin}/`, connection, (url) => { opened.push(url); }), false);
  const logs = [];
  const failing = createExternalOpener({ connection, openExternal: async () => { throw new Error("no browser"); },
    log: (fields) => logs.push(fields) });
  assert.equal(failing("https://example.com/"), true);
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(opened, ["https://example.com/x%20y"]);
  assert.deepEqual(logs, [{ event: "desktop.external_link.failed" }]);
});

test("external opens are rate limited per window: one per 2 s, the rest dropped and logged once", async () => {
  let clock = 1_000_000;
  const opened = [];
  const logs = [];
  const open = createExternalOpener({ connection, openExternal: (url) => { opened.push(url); },
    now: () => clock, log: (fields) => logs.push(fields) });
  assert.equal(open("https://a.example.com/"), true);
  for (let i = 0; i < 50; i++) { clock += 10; assert.equal(open(`https://spam.example.com/${i}`), false); }
  assert.equal(open("javascript:alert(1)"), false);
  clock += 2000;
  assert.equal(open("https://b.example.com/"), true);
  clock += 1;
  assert.equal(open("https://c.example.com/"), false);
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(opened, ["https://a.example.com/", "https://b.example.com/"]);
  assert.deepEqual(logs, [
    { event: "desktop.external_link.throttled", interval_ms: 2000 },
    { event: "desktop.external_link.throttled", interval_ms: 2000 },
  ]);
});

test("target=_blank, window.open and middle-click go to the browser only after trusted input", async () => {
  const contents = new EventEmitter();
  let open;
  contents.setWindowOpenHandler = (handler) => { open = handler; };
  const opened = [];
  let clock = 0;
  const activation = guardUiNavigation(contents, connection, (url) => { opened.push(url); }, { now: () => clock, log: () => {} });
  for (const disposition of ["foreground-tab", "new-window", "background-tab"]) {
    clock += 5000;
    activation.grant();
    assert.deepEqual(open({ url: "https://heinzel.team/learn", disposition, frameName: "_blank" }), { action: "deny" });
  }
  for (const url of ["javascript:alert(1)", "file:///etc/passwd", "http://127.0.0.1:30124/", `${connection.origin}/x`]) {
    clock += 5000;
    activation.grant();
    assert.deepEqual(open({ url, disposition: "foreground-tab" }), { action: "deny" });
  }
  assert.deepEqual(open(undefined), { action: "deny" });
  clock += 5000;
  activation.grant();
  for (let i = 0; i < 20; i++) assert.deepEqual(open({ url: `https://embed.example.com/${i}` }), { action: "deny" });
  let blocked = 0;
  const event = (url) => ({ url, isMainFrame: true, preventDefault: () => { blocked++; } });
  clock += 5000;
  activation.grant();
  contents.emit("will-navigate", event(`${connection.origin}/heinzel`));
  contents.emit("will-navigate", event("https://example.com/same-window"));
  contents.emit("will-navigate", event("data:text/html,x"));
  assert.equal(blocked, 2);
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(opened, [
    "https://heinzel.team/learn", "https://heinzel.team/learn", "https://heinzel.team/learn",
    "https://embed.example.com/0", "https://example.com/same-window",
  ]);
});

test("scripted clicks and window.open without trusted input never reach the OS opener", async () => {
  const contents = new EventEmitter();
  let open;
  contents.setWindowOpenHandler = (handler) => { open = handler; };
  const opened = [], logs = [];
  let clock = 10_000;
  const activation = guardUiNavigation(contents, connection, (url) => { opened.push(url); },
    { now: () => clock, log: (fields) => logs.push(fields) });
  const sound = "https://www.youtube.com/watch?v=abcdefghijk";
  // A page script's anchor.click() on target=_blank arrives as a window-open request with no gesture.
  assert.deepEqual(open({ url: sound, disposition: "foreground-tab", frameName: "_blank" }), { action: "deny" });
  assert.deepEqual(open({ url: sound, disposition: "new-window" }), { action: "deny" });
  let blocked = 0;
  contents.emit("will-navigate", { url: sound, isMainFrame: true, preventDefault: () => { blocked++; } });
  assert.equal(blocked, 1);
  // Trusted input allows exactly one open within the activation window, and it expires.
  activation.grant();
  open({ url: sound });
  clock += 5000;
  open({ url: sound });
  activation.grant();
  clock += 1001;
  open({ url: sound });
  // App routes never need a gesture.
  contents.emit("will-navigate", { url: `${connection.origin}/heinzel`, isMainFrame: true, preventDefault: () => { blocked++; } });
  assert.equal(blocked, 1);
  activation.grant();
  clock += 500;
  open({ url: sound });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(opened, [sound, sound]);
  assert.deepEqual(logs, [{ event: "desktop.external_link.without_gesture" }, { event: "desktop.external_link.without_gesture" }]);
});

/** A fake webContents: native input reaches it for any frame; window-open details carry no frame or gesture. */
function embedContents() {
  const contents = new EventEmitter();
  contents.setWindowOpenHandler = (handler) => { contents.open = handler; };
  return contents;
}

// Electron 45 window-open details from a click in the cross-origin YouTube embed: the referrer is the embed.
const fromEmbed = (url) => ({
  url, frameName: "_blank", features: "", disposition: "foreground-tab",
  referrer: { url: "https://www.youtube-nocookie.com/embed/abcdefghijk", policy: "strict-origin-when-cross-origin" },
});

test("a click inside a cross-origin embed opens its link once in the default browser", async () => {
  const contents = embedContents();
  const opened = [], logs = [];
  let clock = 10_000;
  guardUiNavigation(contents, connection, (url) => { opened.push(url); }, { now: () => clock, log: (fields) => logs.push(fields) });
  // Before the fix only the main-frame preload granted, so this open was refused as without_gesture.
  contents.emit("input-event", {}, { type: "mouseDown" });
  contents.emit("input-event", {}, { type: "mouseUp" });
  assert.deepEqual(contents.open(fromEmbed("https://support.google.com/youtube/answer/14328491")), { action: "deny" });
  clock += 5000;
  contents.emit("before-mouse-event", {}, { type: "mouseDown", button: "left" });
  contents.open(fromEmbed("https://accounts.google.com/ServiceLogin?service=youtube"));
  clock += 5000;
  contents.emit("before-input-event", {}, { type: "keyDown", key: "Enter" });
  contents.open(fromEmbed("https://www.youtube.com/watch?v=abcdefghijk"));
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(opened, [
    "https://support.google.com/youtube/answer/14328491",
    "https://accounts.google.com/ServiceLogin?service=youtube",
    "https://www.youtube.com/watch?v=abcdefghijk",
  ]);
  assert.deepEqual(logs, []);
});

test("an embed's open without a gesture, after only moves or key-ups, or to another scheme is refused", async () => {
  const contents = embedContents();
  const opened = [], logs = [];
  let clock = 10_000;
  guardUiNavigation(contents, connection, (url) => { opened.push(url); }, { now: () => clock, log: (fields) => logs.push(fields) });
  const ad = "https://ads.example.com/landing";
  contents.open(fromEmbed(ad));
  for (const type of ["mouseMove", "mouseEnter", "mouseWheel", "keyUp", "char", "gestureScrollBegin", undefined]) {
    contents.emit("input-event", {}, { type });
    contents.open(fromEmbed(ad));
  }
  contents.emit("input-event", {}, undefined);
  contents.open(fromEmbed(ad));
  // A gesture expires after its window and is spent by one open; a burst gets nothing more.
  contents.emit("input-event", {}, { type: "mouseDown" });
  clock += 1001;
  contents.open(fromEmbed(ad));
  for (const url of ["javascript:alert(1)", "file:///etc/passwd", "vnd.youtube://abcdefghijk", "intent://x#Intent;end", "http://192.168.1.2/"]) {
    clock += 5000;
    contents.emit("input-event", {}, { type: "mouseDown" });
    assert.deepEqual(contents.open(fromEmbed(url)), { action: "deny" });
  }
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(opened, []);
  assert.deepEqual(logs, [{ event: "desktop.external_link.without_gesture" }]);
});

test("typing is no gesture: only Enter among native key presses lets an embed open one link", async () => {
  const contents = embedContents();
  const opened = [];
  let clock = 10_000;
  guardUiNavigation(contents, connection, (url) => { opened.push(url); }, { now: () => clock, log: () => {} });
  const ad = "https://ads.example.com/landing";
  // An embed timer popup right after the person typed into the composer.
  for (const key of ["a", " ", "Tab", "Backspace", undefined]) {
    for (const type of ["rawKeyDown", "keyDown"]) contents.emit("before-input-event", {}, { type, key });
    assert.deepEqual(contents.open(fromEmbed(ad)), { action: "deny" });
  }
  clock += 5000;
  contents.emit("before-input-event", {}, { type: "rawKeyDown", key: "Enter" });
  contents.open(fromEmbed(ad));
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(opened, [ad]);
});

test("mailto: opens only after the main frame's own gesture, never from native input an embed received", async () => {
  const contents = embedContents();
  const opened = [];
  let clock = 10_000;
  const activation = guardUiNavigation(contents, connection, (url) => { opened.push(url); }, { now: () => clock, log: () => {} });
  const draft = "mailto:a@example.com?subject=Hi&body=Text";
  // A click inside the embed reaches only the main process; the embed then asks for a prefilled draft.
  contents.emit("input-event", {}, { type: "mouseDown" });
  assert.deepEqual(contents.open(fromEmbed(draft)), { action: "deny" });
  clock += 5000;
  contents.emit("before-mouse-event", {}, { type: "mouseDown" });
  contents.emit("will-navigate", { url: draft, isMainFrame: true, preventDefault: () => {} });
  clock += 5000;
  // The preload reports a trusted click in the product's own document.
  activation.grant("frame");
  contents.emit("will-navigate", { url: draft, isMainFrame: true, preventDefault: () => {} });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(opened, [draft]);
});

test("native input grants change nothing for main-frame navigation and app routes", async () => {
  const contents = embedContents();
  const opened = [];
  let clock = 10_000;
  guardUiNavigation(contents, connection, (url) => { opened.push(url); }, { now: () => clock, log: () => {} });
  let blocked = 0;
  const event = (url) => ({ url, isMainFrame: true, preventDefault: () => { blocked++; } });
  contents.emit("will-navigate", event(`${connection.origin}/heinzel`));
  contents.emit("will-navigate", event("https://example.com/no-gesture"));
  contents.emit("input-event", {}, { type: "mouseDown" });
  contents.emit("will-navigate", event("https://example.com/clicked"));
  contents.emit("will-navigate", event("https://example.com/second"));
  assert.equal(blocked, 3);
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(opened, ["https://example.com/clicked"]);
});

test("user activation expires after its window and is consumed by one open", () => {
  let clock = 0;
  const activation = createUserActivation({ now: () => clock, windowMs: 1000 });
  assert.equal(activation.consume(), false);
  activation.grant();
  clock = 1000;
  assert.equal(activation.consume(), true);
  assert.equal(activation.consume(), false);
  activation.grant();
  clock = 2001;
  assert.equal(activation.consume(), false);
  // A frame-only open needs the main frame's gesture; native input alone never satisfies it, and either is spent.
  activation.grant();
  assert.equal(activation.consume(true), false);
  assert.equal(activation.consume(), false);
  activation.grant("frame");
  assert.equal(activation.consume(true), true);
  assert.equal(activation.consume(), false);
});

test("the actual navigation handlers block cross-origin main-frame redirects and popups", () => {
  const contents = new EventEmitter();
  let open;
  contents.setWindowOpenHandler = (handler) => { open = handler; };
  guardUiNavigation(contents, connection, () => {});
  let blocked = 0;
  const event = (url, isMainFrame = true) => ({ url, isMainFrame, preventDefault: () => { blocked++; } });
  contents.emit("will-navigate", event(`${connection.origin}/heinzel`));
  contents.emit("will-navigate", event("https://example.com/"));
  contents.emit("will-redirect", event("https://example.com/"));
  contents.emit("will-redirect", event(`${connection.origin}/profile`));
  contents.emit("will-redirect", event("https://example.com/embed", false));
  assert.equal(blocked, 2);
  assert.deepEqual(open({ url: "https://example.com/" }), { action: "deny" });
  assert.deepEqual(open({ url: "https://www.youtube.com/watch?v=abcdefghijk" }), { action: "deny" });
});

test("calendar Join and Open in calendar links classify as external; unsafe targets stay denied", () => {
  // #658's meeting and calendar links, under #686's public-host classification.
  const meetings = [
    "https://zoom.us/j/12345678901", "https://acme.zoom.us/j/12345678901", "https://meet.google.com/abc-defg-hij",
    "https://teams.microsoft.com/l/meetup-join/x", "https://acme.webex.com/meet/a",
    "https://www.google.com/calendar/event?eid=abc", "https://calendar.google.com/calendar/event?eid=abc",
  ];
  const denied = [
    "https://user:pass@zoom.us/j/1", "zoommtg://zoom.us/join", "javascript:alert(1)", "file:///etc/passwd", "not a URL",
  ];
  for (const url of meetings) assert.deepEqual(classifyUiLink(url, connection), { kind: "external", url });
  for (const url of denied) assert.deepEqual(classifyUiLink(url, connection), { kind: "deny" });
});

test("quit while lifecycle authentication is pending never constructs a window", async () => {
  let finish;
  let stopping = false;
  let created = 0;
  const opened = openProductUi({
    connection, lifecycle: () => new Promise((resolve) => { finish = resolve; }),
    createWindow: () => { created++; }, prepareWindow: () => {}, cancelled: () => stopping,
  });
  stopping = true;
  finish();
  await assert.rejects(opened, /cancelled/);
  assert.equal(created, 0);
});

test("quit during UI loading destroys the window without showing it", async () => {
  let finish;
  let loaded;
  const loading = new Promise((resolve) => { loaded = resolve; });
  let stopping = false;
  let destroyed = false;
  let shown = 0;
  const window = {
    isDestroyed: () => destroyed,
    destroy: () => { destroyed = true; },
    show: () => { shown++; },
    loadURL: () => new Promise((resolve) => { finish = resolve; loaded(); }),
  };
  const opened = openProductUi({ connection, lifecycle: async () => {}, createWindow: () => window,
    prepareWindow: () => {}, cancelled: () => stopping });
  await loading;
  stopping = true;
  finish();
  await assert.rejects(opened, /cancelled/);
  assert.equal(destroyed, true);
  assert.equal(shown, 0);
});

test("failed UI load destroys its hidden native window", async () => {
  let destroyed = false;
  const window = {
    isDestroyed: () => destroyed, destroy: () => { destroyed = true; },
    show: () => assert.fail("A failed window must stay hidden"),
    loadURL: async () => { throw new Error("Load failed"); },
  };
  await assert.rejects(openProductUi({ connection, lifecycle: async () => {}, createWindow: () => window,
    prepareWindow: () => {}, cancelled: () => false }), /Load failed/);
  assert.equal(destroyed, true);
});

test("a stalled UI load times out, destroys its window and cannot show on late settlement", async () => {
  await Promise.all([false, true].map(async (rejects) => {
    let expire, settle, destroyed = false, shown = 0, cleared = false;
    const window = {
      isDestroyed: () => destroyed, destroy: () => { destroyed = true; }, show: () => { shown++; },
      loadURL: () => new Promise((resolve, reject) => { settle = rejects ? reject : resolve; }),
    };
    const opened = openProductUi({ connection, lifecycle: async () => {}, createWindow: () => window,
      prepareWindow: () => {}, cancelled: () => false,
      schedule: (callback, delay) => { assert.equal(delay, 15000); expire = callback; return 42; },
      unschedule: (timer) => { assert.equal(timer, 42); cleared = true; },
    });
    await new Promise(setImmediate);
    expire();
    await assert.rejects(opened, { name: "TimeoutError" });
    assert.equal(destroyed, true);
    assert.equal(cleared, true);
    settle(new Error("late"));
    await new Promise(setImmediate);
    assert.equal(shown, 0);
  }));
});

test("a meeting's join link opens in the system's browser, which hands it to the meeting app (pp0x)", async () => {
  const contents = new EventEmitter();
  let open;
  contents.setWindowOpenHandler = (handler) => { open = handler; };
  const system = [], inBrowser = [];
  let clock = 0;
  const activation = guardUiNavigation(contents, connection, (url) => { system.push(url); }, {
    now: () => clock, log: () => {}, browserOn: () => true, browser: (url) => { inBrowser.push(url); },
  });
  const click = (url) => { clock += 5000; activation.grant("frame"); open({ url }); };
  // The built-in browser refuses zoommtg: and the like, so a join link there never reaches the meeting app.
  for (const url of [
    "https://zoom.us/j/12345678901",
    "https://acme.zoom.us/j/123?pwd=abc",
    "https://meet.google.com/abc-defg-hij",
    "https://teams.microsoft.com/l/meetup-join/19%3a",
    "https://acme.webex.com/meet/someone",
  ]) click(url);
  // Lookalike hosts stay in the built-in browser; without a gesture nothing opens.
  click("https://zoom.us.example.com/j/1");
  click("https://notzoom.us/j/1");
  clock += 5000; open({ url: "https://zoom.us/j/scripted" });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(system, [
    "https://zoom.us/j/12345678901",
    "https://acme.zoom.us/j/123?pwd=abc",
    "https://meet.google.com/abc-defg-hij",
    "https://teams.microsoft.com/l/meetup-join/19%3a",
    "https://acme.webex.com/meet/someone",
  ]);
  assert.deepEqual(inBrowser, ["https://zoom.us.example.com/j/1", "https://notzoom.us/j/1"]);
});

test("the window's own open (sidebar Open in browser) needs the person's gesture and shares the rate limit", async () => {
  const contents = new EventEmitter();
  contents.setWindowOpenHandler = () => {};
  const opened = [];
  let clock = 10_000;
  const activation = guardUiNavigation(contents, connection, (url) => { opened.push(url); }, { now: () => clock, log: () => {} });
  assert.equal(activation.open("https://example.com/a"), false);
  activation.grant();
  assert.equal(activation.open("https://example.com/b"), true);
  activation.grant();
  assert.equal(activation.open("https://example.com/c"), false);
  clock += 5000;
  activation.grant();
  assert.equal(activation.open("file:///etc/passwd"), false);
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(opened, ["https://example.com/b"]);
});

test("links open in the built-in browser when the setting is on, in the system's browser when off, mailto always outside", async () => {
  const contents = new EventEmitter();
  let open;
  contents.setWindowOpenHandler = (handler) => { open = handler; };
  const system = [], inBrowser = [];
  let on = true, clock = 0;
  const activation = guardUiNavigation(contents, connection, (url) => { system.push(url); }, {
    now: () => clock, log: () => {}, browserOn: () => on, browser: (url) => { inBrowser.push(url); },
  });
  // The person's click in the product's own document, as the preload reports it.
  const click = (url) => { clock += 5000; activation.grant("frame"); open({ url }); };
  click("https://heinzel.team/learn");
  click("http://example.com/plain");
  click("http://127.0.0.1:30124/private");
  click("mailto:someone@example.com");
  on = false;
  click("https://heinzel.team/learn");
  // Without the person's own input, nothing opens anywhere.
  clock += 5000; on = true; open({ url: "https://example.com/scripted" });
  // Two links inside half a second: the second is dropped.
  clock += 5000; activation.grant(); open({ url: "https://a.example.com/" }); activation.grant(); open({ url: "https://b.example.com/" });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(inBrowser, ["https://heinzel.team/learn", "http://example.com/plain", "http://127.0.0.1:30124/private", "https://a.example.com/"]);
  assert.deepEqual(system, ["mailto:someone@example.com", "https://heinzel.team/learn"]);
  // The window's own "Open in browser" always goes to the system.
  clock += 5000; activation.grant();
  assert.equal(activation.open("https://heinzel.team/out"), true);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(system.at(-1), "https://heinzel.team/out");
});
