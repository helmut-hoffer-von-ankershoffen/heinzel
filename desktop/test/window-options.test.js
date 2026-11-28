import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { runInNewContext } from "node:vm";
import { TITLEBAR_HEIGHT, TITLEBAR_INSET_LEFT, WINDOW_BUTTON, windowOptions } from "../src/window-options.js";
import { mainSource } from "./main-source.js";

const main = mainSource();
const preload = await readFile(new URL("../src/preload.cjs", import.meta.url), "utf8");

test("macOS hides the native title bar and insets the traffic lights into the 44 px row", () => {
  assert.equal(TITLEBAR_HEIGHT, 44);
  assert.deepEqual(windowOptions("darwin"), {
    width: 1100, height: 760, show: false, title: "Heinzelmännchen",
    titleBarStyle: "hiddenInset", trafficLightPosition: { x: 14, y: 15 },
  });
});

test("the traffic lights' centre is the 44 px row's centre, the line of the sidebar's toolbar icons", () => {
  const { y } = windowOptions("darwin").trafficLightPosition;
  // Electron's title bar is the button plus `y` above and below it, so the centre is y + button / 2.
  assert.equal(y + WINDOW_BUTTON / 2, TITLEBAR_HEIGHT / 2);
});

test("the web, Electron and the Swift app share one title bar row", async () => {
  const swift = await readFile(new URL("../../apple/App/WindowButtons.swift", import.meta.url), "utf8");
  assert.match(swift, new RegExp(`static let rowHeight: CGFloat = ${TITLEBAR_HEIGHT}\\b`));
  assert.match(swift, new RegExp(`static let insetLeft: CGFloat = ${TITLEBAR_INSET_LEFT}\\b`));
  const workspace = await readFile(new URL("../../apple/App/WorkspaceView.swift", import.meta.url), "utf8");
  assert.match(workspace, /titlebar: Object\.freeze\(\{ height: \\\(Int\(WindowButtons\.rowHeight\)\)/);
});

test("Windows and Linux keep the native frame", () => {
  for (const platform of ["win32", "linux"]) {
    const options = windowOptions(platform);
    assert.deepEqual(options, { width: 1100, height: 760, show: false, title: "Heinzelmännchen" });
  }
});

test("the window spreads the platform options and relays full screen to the web", () => {
  assert.match(main, /\.\.\.windowOptions\(process\.platform\),\n\s+webPreferences: \{/);
  assert.match(main, /window\.on\("enter-full-screen", \(\) => window\.webContents\.send\("hz:fullscreen", true\)\)/);
  assert.match(main, /window\.on\("leave-full-screen", \(\) => window\.webContents\.send\("hz:fullscreen", false\)\)/);
});

class FakeSelect { constructor(attributes) { this.attributes = attributes; } hasAttribute(name) { return this.attributes.includes(name); } }

function loadPreload(platform) {
  const exposed = {};
  const listeners = new Map();
  const invoked = [];
  const ipcRenderer = {
    invoke: (...args) => { invoked.push(args); return Promise.resolve(null); },
    on: (channel, listener) => listeners.set(channel, listener),
    removeListener: (channel, listener) => { if (listeners.get(channel) === listener) listeners.delete(channel); },
  };
  const contextBridge = { exposeInMainWorld: (name, value) => { exposed[name] = value; } };
  const documentListeners = [];
  const handlers = new Map();
  const document = { addEventListener: (name, handler, capture) => {
    assert.equal(typeof handler, "function"); assert.equal(capture, true); documentListeners.push(name);
    handlers.set(name, handler);
  } };
  runInNewContext(preload, {
    require: (name) => { assert.equal(name, "electron"); return { contextBridge, ipcRenderer }; },
    globalThis: { navigator: { platform } },
    document,
    HTMLSelectElement: FakeSelect,
  });
  assert.deepEqual(documentListeners, ["pointerdown", "keydown", "click", "pointerup", "change", "click"]);
  return { bridge: exposed.heinzelDesktop, listeners, invoked, handlers };
}

test("only a trusted change of the album's track menu counts as the person's input", () => {
  const { invoked, handlers } = loadPreload("MacIntel");
  const change = handlers.get("change");
  change({ isTrusted: true, target: new FakeSelect(["data-album-track"]) });
  change({ isTrusted: false, target: new FakeSelect(["data-album-track"]) });
  change({ isTrusted: true, target: new FakeSelect([]) });
  change({ isTrusted: true, target: { hasAttribute: () => true } });
  assert.deepEqual(invoked, [["hz:user-activation"]]);
});

test("the bridge exposes frozen macOS insets and none elsewhere", () => {
  const mac = loadPreload("MacIntel").bridge;
  assert.deepEqual({ ...mac.titlebar }, { height: TITLEBAR_HEIGHT, left: TITLEBAR_INSET_LEFT, right: 0 });
  assert.ok(Object.isFrozen(mac.titlebar) && Object.isFrozen(mac));
  assert.equal(loadPreload("Win32").bridge.titlebar, null);
  assert.equal(loadPreload("Linux x86_64").bridge.titlebar, null);
});

test("onFullscreen delivers a boolean and unsubscribes", () => {
  const { bridge, listeners } = loadPreload("MacIntel");
  const seen = [];
  const stop = bridge.onFullscreen((full) => seen.push(full));
  listeners.get("hz:fullscreen")({}, true);
  listeners.get("hz:fullscreen")({}, "yes");
  stop();
  assert.equal(listeners.has("hz:fullscreen"), false);
  assert.deepEqual(seen, [true, false]);
});

test("the audio bridge asks main for system loopback and arms only known sources", () => {
  const { bridge, invoked } = loadPreload("MacIntel");
  void bridge.systemAudio();
  for (const source of ["system", "workspace", "screen", undefined]) void bridge.audioSource(source);
  assert.deepEqual(invoked, [["hz:system-audio"], ["hz:audio-source", "system"], ["hz:audio-source", "workspace"],
    ["hz:audio-source", "workspace"], ["hz:audio-source", "workspace"]]);
});
