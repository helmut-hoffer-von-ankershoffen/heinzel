import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import test from "node:test";
import { createPublicMediaHandler, publicMediaUrl } from "../src/public-media.js";

const screenshot = `https://raw.githubusercontent.com/fictional-lab/harbor/${"a".repeat(40)}/docs/ui.png`;
const sound = "https://www.youtube.com/watch?v=abcdefghijk";
const artist = "https://latent-heinzels.heinzel.team/";
const connection = { origin: "http://127.0.0.1:30123", token: "synthetic_native_ui_test_token_1234567890" };

test("only bounded canonical immutable rasters and exact soundscape links may reach the browser", () => {
  for (const url of [screenshot, screenshot.replace(".png", ".jpg"), screenshot.replace(".png", ".webp"),
    screenshot.replace("docs/ui.png", `${"d".repeat(200)}/${"f".repeat(200)}.png`), sound])
    assert.equal(publicMediaUrl(url), url);
  for (const page of [artist, "https://latent-heinzels.com/", "https://hard-felt.com/"])
    assert.equal(publicMediaUrl(page), page);
  const album = "https://latent-heinzels.com/stay-close-until-we-see-the-light/";
  for (const page of [album, album + "movie/1/", album + "movie/14/"]) assert.equal(publicMediaUrl(page), page);
  for (const page of [album + "movie/0/", album + "movie/15/", album + "movie/1", album + "other/", album + "?x=1",
    album.replace("latent-heinzels.com", "evil.example"), "https://latent-heinzels.com/other-album/"])
    assert.equal(publicMediaUrl(page), null);
  for (const url of ["https://www.latent-heinzels.com/", "https://www.hard-felt.com/", "https://latent-heinzels.com.evil.example/",
    "https://hard-felt.com/other", "http://hard-felt.com/", "https://evil.hard-felt.com/"]) assert.equal(publicMediaUrl(url), null);
  for (const url of ["https://latentheinzels.heinzel.team/", artist + "other", artist + "?other", null, {}, "x".repeat(1025), "file:///tmp/a.png", "javascript:alert(1)",
    "http://127.0.0.1/image.png", sound.replace("https:", "http:"), sound.replace("www.youtube.com", "www.youtube.com.evil.example"),
    sound + "&token=secret", sound + "#token=secret", sound.replace("www.youtube.com", "user:secret@www.youtube.com"),
    sound.replace("www.youtube.com", "www.youtube.com:443"), sound.replace("abcdefghijk", "bad"),
    screenshot.replace("raw.githubusercontent.com", "raw.githubusercontent.com.evil.example"),
    screenshot.replace("raw.githubusercontent.com", "user:secret@raw.githubusercontent.com"),
    screenshot.replace("a".repeat(40), "main"), screenshot.replace("docs/ui.png", "docs/../ui.png"),
    screenshot.replace("docs/ui.png", "docs//ui.png"), screenshot.replace("docs/ui.png", "docs/%2e%2e/ui.png"),
    screenshot.replace("docs/ui.png", "docs/%2f%2fevil.example/ui.png"),
    screenshot.replace("ui.png", "ui.svg"), screenshot.replace("ui.png", "%75i.png"), screenshot + "?token=secret",
    screenshot + "#secret", screenshot.replace("https:", "http:")]) assert.equal(publicMediaUrl(url), null);
});

test("only the current owning main frame hands off media and opener failures stay closed", async () => {
  const frame = { isDestroyed: () => false, processId: 1, frameToken: "main", detached: false, url: connection.origin + "/" };
  const sender = { mainFrame: frame, isDestroyed: () => false };
  const window = { isDestroyed: () => false };
  let resolved = window, selected = connection, fail = false;
  const opened = [];
  const handler = createPublicMediaHandler({ windows: new WeakSet([window]), fromWebContents: () => resolved,
    connection: () => selected, openExternal: async (url) => { if (fail) throw new Error("unavailable"); opened.push(url); } });
  const event = { sender, senderFrame: frame };
  assert.equal(await handler(event, screenshot), true);
  assert.equal(await handler(event, sound), true);
  for (const bad of [
    { ...event, senderFrame: { ...frame, frameToken: "child" } },
    { ...event, senderFrame: { ...frame, processId: 2 } },
    { ...event, senderFrame: { ...frame, detached: true } },
    { ...event, senderFrame: null },
    { ...event, senderFrame: { ...frame, isDestroyed: () => true } },
    { ...event, senderFrame: { ...frame, url: "https://example.com/" } },
    { ...event, sender: { ...sender, isDestroyed: () => true } },
    { ...event, sender: { ...sender, mainFrame: { ...frame, isDestroyed: () => true } } },
  ]) assert.equal(await handler(bad, sound), false);
  assert.equal(await handler(event, "file:///tmp/a.png"), false);
  selected = null;
  assert.equal(await handler(event, sound), false);
  selected = connection;
  resolved = {};
  assert.equal(await handler(event, sound), false);
  resolved = null;
  assert.equal(await handler(event, sound), false);
  resolved = window;
  window.isDestroyed = () => true;
  assert.equal(await handler(event, sound), false);
  window.isDestroyed = () => false;
  fail = true;
  assert.equal(await handler(event, sound), false);
  assert.deepEqual(opened, [screenshot, sound]);
});

test("the isolated preload exposes no opener and requires trusted activated primary anchor clicks", async () => {
  let click, exposed;
  const invoked = [], results = [], sent = [], listeners = {};
  class Element {}
  class Anchor extends Element {
    href = sound;
    dispatchEvent(event) { results.push(event.detail); }
    closest() { return this; }
  }
  const activation = { isActive: true };
  const context = vm.createContext({
    require: () => ({ contextBridge: { exposeInMainWorld: (_name, api) => { exposed = api; } },
      ipcRenderer: { on() {}, invoke: async (channel, url) => {
        if (channel === "hz:user-activation") sent.push([channel]); else invoked.push([channel, url]);
        return false;
      } } }),
    document: { addEventListener: (name, handler, capture) => {
      assert.equal(capture, true);
      if (name === "click" && listeners.click) click = handler;
      (listeners[name] ??= []).push(handler);
    } },
    navigator: { userActivation: activation }, Element, HTMLAnchorElement: Anchor,
    CustomEvent: class { constructor(name, options) { this.name = name; this.detail = options.detail; } },
  });
  vm.runInContext(readFileSync(new URL("../src/preload.cjs", import.meta.url), "utf8"), context);
  assert.deepEqual(Object.keys(exposed), [
    "workspaces", "album", "albums", "clientFlavor",
    "workspaceAudio", "browserPlayerChrome", "albumSurface", "titlebar", "browser", "onPlayerIntent", "player", "linkMode", "lifecycle", "about", "systemAudio", "audioSource",
    "onFullscreen",
  ]);
  assert.equal(exposed.clientFlavor, "electron");
  assert.equal(exposed.browserPlayerChrome, true);
  assert.deepEqual(Object.keys(exposed.workspaces), ["currentName", "open"]);
  const anchor = new Anchor();
  let prevented = 0;
  const event = { isTrusted: true, button: 0, target: anchor, preventDefault: () => { prevented++; } };
  click({ ...event, isTrusted: false });
  click({ ...event, button: 1 });
  click({ ...event, target: {} });
  activation.isActive = false;
  click(event);
  activation.isActive = true;
  assert.deepEqual(invoked, []);
  click(event);
  await Promise.resolve();
  assert.deepEqual(invoked, [["hz:public-media", sound]]);
  assert.equal(prevented, 1);
  assert.deepEqual(results, [false]);
  assert.deepEqual(Object.keys(listeners), ["pointerdown", "keydown", "click", "pointerup", "change"]);
});

test("the isolated preload reports only trusted input as a user activation", () => {
  const listeners = {}, sent = [];
  class Base { closest() { return null; } }
  class Field extends Base { closest(selector) { return selector.includes("textarea") ? this : null; } }
  class Input {
    constructor(seek) { this.seek = seek; }
    hasAttribute(name) { return name === "data-album-seek" && this.seek; }
  }
  class Select {
    constructor(track) { this.track = track; }
    hasAttribute(name) { return name === "data-album-track" && this.track; }
  }
  const context = vm.createContext({
    require: () => ({ contextBridge: { exposeInMainWorld: () => {} },
      ipcRenderer: { on() {}, invoke: async (...args) => { sent.push(args); } } }),
    document: { addEventListener: (name, handler, capture) => { assert.equal(capture, true); (listeners[name] ??= []).push(handler); } },
    navigator: { userActivation: { isActive: false } }, Element: Base, HTMLAnchorElement: class {}, HTMLInputElement: Input, HTMLSelectElement: Select, CustomEvent: class {},
  });
  vm.runInContext(readFileSync(new URL("../src/preload.cjs", import.meta.url), "utf8"), context);
  for (const name of ["pointerdown", "keydown", "click"]) listeners[name][0]({ isTrusted: false, button: 0, target: {} });
  assert.deepEqual(sent, []);
  // Typing, and Enter or Space inside a field, is no activation.
  for (const key of ["a", "Tab", undefined]) listeners.keydown[0]({ isTrusted: true, key, target: {} });
  for (const key of ["Enter", " "]) listeners.keydown[0]({ isTrusted: true, key, target: new Field() });
  assert.deepEqual(sent, []);
  for (const name of ["pointerdown", "keydown", "click"]) listeners[name][0]({ isTrusted: true, button: 0, key: "Enter", target: {} });
  listeners.pointerup[0]({ isTrusted: false, target: new Input(true) });
  listeners.pointerup[0]({ isTrusted: true, target: new Input(false) });
  assert.equal(sent.length, 3);
  listeners.pointerup[0]({ isTrusted: true, target: new Input(true) });
  assert.deepEqual(sent, Array.from({ length: 4 }, () => ["hz:user-activation"]));
  // A track chosen in the native select menu sends no pointer event to the page: its trusted change is the input.
  listeners.change[0]({ isTrusted: false, target: new Select(true) });
  listeners.change[0]({ isTrusted: true, target: new Select(false) });
  listeners.change[0]({ isTrusted: true, target: {} });
  assert.equal(sent.length, 4);
  listeners.change[0]({ isTrusted: true, target: new Select(true) });
  assert.equal(sent.length, 5);
});

test("About links use keyed IPC only after an activated click inside the dialog", async () => {
  let click, exposed;
  const invoked = [];
  class Element {}
  class Anchor extends Element {
    href = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel";
    inAbout = true;
    closest(selector) { return selector.startsWith("[data-hz-about-dialog]") && this.inAbout ? this : null; }
  }
  const activation = { isActive: true };
  vm.runInNewContext(readFileSync(new URL("../src/preload.cjs", import.meta.url), "utf8"), {
    require: () => ({
      contextBridge: { exposeInMainWorld: (_name, api) => { exposed = api; } },
      ipcRenderer: { on() {}, invoke: async (...args) => { invoked.push(args); return true; } },
    }),
    document: { addEventListener: (_name, handler) => { click = handler; } },
    navigator: { userActivation: activation }, Element, HTMLAnchorElement: Anchor,
  });
  assert.equal(exposed.openAboutLink, undefined);
  const anchor = new Anchor();
  let prevented = 0;
  const event = { isTrusted: true, button: 0, target: anchor, preventDefault: () => { prevented++; } };
  click({ ...event, isTrusted: false });
  click({ ...event, button: 1 });
  click({ ...event, defaultPrevented: true });
  activation.isActive = false;
  click(event);
  activation.isActive = true;
  anchor.inAbout = false;
  click(event);
  anchor.inAbout = true;
  assert.deepEqual(invoked, []);
  click(event);
  anchor.href += "/releases/tag/v0.9.38";
  click(event);
  anchor.href = "https://example.com/releases/tag/v0.9.38";
  click(event);
  await Promise.resolve();
  assert.deepEqual(invoked, [["hz:about-link", "repository", null], ["hz:about-link", "release", "0.9.38"]]);
  assert.equal(prevented, 2);
});
