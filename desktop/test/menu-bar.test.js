import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import test from "node:test";
import { DEFAULTS } from "../src/settings-store.js";
import { appMenuTemplate, menuScript } from "../src/app-menu.js";
import {
  createMenuBar, dockPolicy, isPanelUrl, panelBounds, panelRequest, panelUrl, PANEL_MAX_HEIGHT, PANEL_WIDTH, SHORTCUT,
} from "../src/menu-bar.js";

const token = "t".repeat(40);
const local = Object.freeze({ origin: "http://127.0.0.1:8123", token });

test("the item and the ⌥Space shortcut are on by default", () => {
  assert.equal(DEFAULTS.menuBarItem, true);
  assert.equal(DEFAULTS.menuBarShortcut, true);
  assert.equal(SHORTCUT, "Alt+Space");
});

test("closing the window hides the Dock icon only while the item is on", () => {
  assert.equal(dockPolicy({ trayShown: true, windowVisible: false }), "hide");
  assert.equal(dockPolicy({ trayShown: true, windowVisible: true }), "show");
  assert.equal(dockPolicy({ trayShown: false, windowVisible: false }), "show");
});

test("the panel page carries its session in the fragment and accepts only itself", () => {
  const url = panelUrl(local);
  assert.equal(url, `http://127.0.0.1:8123/?surface=menubar#token=${token}`);
  assert.equal(panelUrl({ origin: local.origin, token: "short" }), null);
  assert.equal(panelUrl(null), null);
  assert.ok(isPanelUrl("http://127.0.0.1:8123/?surface=menubar", local));
  assert.ok(!isPanelUrl("http://127.0.0.1:8123/heinzel?surface=menubar", local));
  assert.ok(!isPanelUrl("https://example.test/?surface=menubar", local));
  assert.ok(!isPanelUrl("not a url", local));
});

test("the panel sits under the icon inside the work area, and above a bottom task bar", () => {
  const area = { x: 0, y: 25, width: 1440, height: 875 };
  assert.deepEqual(panelBounds({ x: 1000, y: 0, width: 24, height: 24 }, area, 400),
    { x: 1000 + 12 - PANEL_WIDTH / 2, y: 28, width: PANEL_WIDTH, height: 400 });
  assert.equal(panelBounds({ x: 1430, y: 0, width: 24, height: 24 }, area, 400).x, 1440 - PANEL_WIDTH - 8);
  assert.equal(panelBounds({ x: 0, y: 0, width: 24, height: 24 }, area, 10_000).height, PANEL_MAX_HEIGHT);
  const bottom = panelBounds({ x: 1000, y: 1050, width: 24, height: 30 }, { x: 0, y: 0, width: 1920, height: 1040 }, 400);
  assert.equal(bottom.y, 1050 - 400 - 4);
});

test("only well-formed panel messages are taken", () => {
  assert.deepEqual(panelRequest({ type: "close" }), { type: "close" });
  assert.deepEqual(panelRequest({ type: "height", value: 300 }), { type: "height", value: 300 });
  assert.equal(panelRequest({ type: "height", value: Number.NaN }), null);
  assert.deepEqual(panelRequest({ type: "open-chat", session: "hz-01ARZ3NDEK" }), { type: "open-chat", session: "hz-01ARZ3NDEK" });
  assert.equal(panelRequest({ type: "open-chat", session: "../settings" }), null);
  assert.equal(panelRequest({ type: "open-chat", session: "x".repeat(129) }), null);
  assert.equal(panelRequest({ type: "navigate", url: "https://example.test" }), null);
  assert.equal(panelRequest("close"), null);
});

test("the menu offers the item and the shortcut, and the page has an Open calendar action", () => {
  const toggled = [];
  const [appMenu] = appMenuTemplate({ name: "Heinzel", send() {}, open() {},
    menuBar: { item: true, shortcut: true, toggle: (key) => toggled.push(key) } });
  const item = appMenu.submenu.find((entry) => entry.label === "Show in Menu Bar");
  const shortcut = appMenu.submenu.find((entry) => entry.label === "Menu Bar Shortcut ⌥Space");
  assert.equal(item.type, "checkbox"); assert.equal(item.checked, true);
  item.click(); shortcut.click();
  assert.deepEqual(toggled, ["menuBarItem", "menuBarShortcut"]);
  const [without] = appMenuTemplate({ name: "Heinzel", send() {}, open() {} });
  assert.equal(without.submenu.some((entry) => entry.label === "Show in Menu Bar"), false);
  assert.match(menuScript("calendar"), /"calendar"/);
});

function fakes({ item = true, shortcut = true } = {}) {
  const live = { connection: local };
  const values = { menuBarItem: item, menuBarShortcut: shortcut };
  const ipc = new EventEmitter();
  const opened = [], external = [], chats = [], calendars = [], registered = [];
  class FakeContents extends EventEmitter {
    constructor() { super(); this.mainFrame = { main: true }; this.url = ""; }
    getURL() { return this.url; }
    setWindowOpenHandler(handler) { this.openHandler = handler; }
  }
  class FakeWindow extends EventEmitter {
    constructor(options) { super(); this.options = options; this.webContents = new FakeContents(); this.visible = false; this.destroyed = false; windows.push(this); }
    loadURL(url) { this.webContents.url = url.split("#")[0]; opened.push(url); return Promise.resolve(); }
    isVisible() { return this.visible; }
    isDestroyed() { return this.destroyed; }
    show() { this.visible = true; }
    hide() { this.visible = false; }
    focus() {}
    destroy() { this.destroyed = true; this.emit("closed"); }
    setBounds(bounds) { this.bounds = bounds; }
  }
  const windows = [];
  class FakeTray extends EventEmitter {
    constructor(image) { super(); this.image = image; trays.push(this); }
    setToolTip(text) { this.tooltip = text; }
    getBounds() { return { x: 1000, y: 0, width: 24, height: 24 }; }
    destroy() { this.destroyed = true; }
  }
  const trays = [];
  const app = new EventEmitter();
  const bar = createMenuBar({
    Tray: FakeTray, BrowserWindow: FakeWindow, app,
    nativeImage: { createFromPath: (file) => ({ file, setTemplateImage(value) { this.template = value; } }) },
    globalShortcut: { register: (key, fn) => { registered.push(key); fakes.trigger = fn; return true; },
      unregister: (key) => registered.splice(registered.indexOf(key), 1) },
    screen: { getDisplayMatching: () => ({ workArea: { x: 0, y: 25, width: 1440, height: 875 } }) },
    ipcMain: ipc, session: { fromPartition: (name) => ({ name }) },
    shell: { openExternal: async (url) => external.push(url) },
    iconPath: "/fixture/menubar-iconTemplate.png", preloadPath: "/fixture/menubar-preload.cjs", platform: "darwin",
    settings: () => ({ get: (key) => values[key] }),
    connection: () => live.connection,
    openChat: (id) => chats.push(id), openCalendar: () => calendars.push(true),
  });
  return { bar, live, values, ipc, opened, external, chats, calendars, registered, windows, trays };
}

test("the item opens a sandboxed panel under the icon and follows the setting", () => {
  const f = fakes();
  f.bar.apply();
  assert.equal(f.trays.length, 1);
  assert.equal(f.trays[0].image.template, true);
  assert.deepEqual(f.registered, [SHORTCUT]);
  f.trays[0].emit("click");
  const [panel] = f.windows;
  assert.equal(panel.visible, true);
  assert.equal(panel.options.frame, false);
  assert.equal(panel.options.webPreferences.sandbox, true);
  assert.equal(panel.options.webPreferences.contextIsolation, true);
  assert.equal(panel.options.webPreferences.nodeIntegration, false);
  assert.equal(f.opened[0], panelUrl(local));
  assert.equal(panel.bounds.y, 28);
  panel.emit("blur");
  assert.equal(panel.visible, false, "the panel closes when it loses focus");
  f.trays[0].emit("click");
  assert.equal(f.windows.length, 1, "the panel page is kept, so a reply in flight is never cut off");
  f.values.menuBarItem = false;
  f.bar.apply();
  assert.equal(f.trays[0].destroyed, true);
  assert.deepEqual(f.registered, [], "no global shortcut without the item");
});

test("the shortcut can be turned off and the item stays", () => {
  const f = fakes({ shortcut: false });
  f.bar.apply();
  assert.equal(f.bar.shown(), true);
  assert.deepEqual(f.registered, []);
});

test("panel messages act only from the panel's own page", () => {
  const f = fakes();
  f.bar.apply();
  f.bar.toggle();
  const [panel] = f.windows;
  const from = (sender, message, frame = sender.mainFrame) => f.ipc.emit("hz:menubar", { sender, senderFrame: frame }, message);
  from(panel.webContents, { type: "height", value: 500 });
  assert.equal(panel.bounds.height, 500);
  from(panel.webContents, { type: "open-chat", session: "hz-ada" });
  assert.deepEqual(f.chats, ["hz-ada"]);
  assert.equal(panel.visible, false);
  from(panel.webContents, { type: "open-calendar" });
  assert.equal(f.calendars.length, 1);
  const stranger = { mainFrame: {}, getURL: () => panel.webContents.url };
  from(stranger, { type: "open-chat", session: "hz-bo" });
  from(panel.webContents, { type: "open-chat", session: "hz-bo" }, { main: false });
  panel.webContents.url = "https://example.test/";
  from(panel.webContents, { type: "open-chat", session: "hz-bo" });
  assert.deepEqual(f.chats, ["hz-ada"], "another page, frame or window is never obeyed");
});

test("links leave for the default browser; the panel never navigates away", () => {
  const f = fakes();
  f.bar.apply();
  f.bar.toggle();
  const [panel] = f.windows;
  let prevented = false;
  panel.webContents.emit("will-navigate", { preventDefault: () => { prevented = true; } }, "https://meet.example.test/abc");
  assert.ok(prevented);
  assert.deepEqual(panel.webContents.openHandler({ url: "https://meet.example.test/x" }), { action: "deny" });
  assert.deepEqual(f.external, ["https://meet.example.test/abc", "https://meet.example.test/x"]);
  assert.deepEqual(panel.webContents.openHandler({ url: "file:///etc/hosts" }), { action: "deny" });
  assert.equal(f.external.length, 2);
});

test("a new workspace gets a new panel page", () => {
  const f = fakes();
  const other = { origin: "https://remote.example.test", token: "r".repeat(40) };
  f.bar.apply();
  f.bar.toggle();
  f.bar.toggle();
  f.live.connection = other;
  f.bar.toggle();
  assert.equal(f.windows.length, 2);
  assert.equal(f.windows[0].destroyed, true, "the old workspace's page and session are gone");
  assert.deepEqual(f.opened, [panelUrl(local), panelUrl(other)]);
  f.live.connection = null;
  f.windows[1].hide();
  f.bar.toggle();
  assert.equal(f.windows[1].visible, false, "no panel without a workspace");
});
