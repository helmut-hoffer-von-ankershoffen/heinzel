import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import test from "node:test";
import { albumSurface, createAlbumSurface } from "../src/album-surface.js";
import { siblingStack } from "../src/sibling-stack.js";

function fixture() {
  let focused;
  const owner = Object.assign(new EventEmitter(), { mainFrame: {}, isDestroyed: () => false, getZoomFactor: () => 1.25,
    isFocused() { return focused === this; }, focus() { focused = this; } });
  const window = Object.assign(new EventEmitter(), {
    webContents: owner, focused: true, isFocused() { return this.focused; }, isDestroyed: () => false,
    getContentSize: () => [1000, 750], contentView: { addChildView() {}, removeChildView() {} },
  });
  const mainFrame = { url: "about:blank", isDestroyed: () => false };
  const contents = Object.assign(new EventEmitter(), { id: 7, mainFrame, zoom: null, closed: false,
    isDestroyed() { return this.closed; }, close() { this.closed = true; this.emit("destroyed"); },
    isFocused() { return focused === this; }, focus() { focused = this; },
    setZoomFactor(zoom) { this.zoom = zoom; }, setWindowOpenHandler(f) { this.open = f; },
  });
  const view = { webContents: contents, setVisible(value) { this.visible = value; }, setBounds(bounds) { this.bounds = bounds; } };
  const opened = [];
  const surface = createAlbumSurface({ window, createView: () => view, openExternal: url => opened.push(url) });
  const prepare = () => ({ frameName: surface.request({ action: "prepare" }), url: "about:blank", features: "" });
  const layout = (extra = {}) => surface.request({ action: "layout", bounds: { x: 8, y: 12, width: 240, height: 320 }, ...extra });
  const event = { sender: contents, senderFrame: mainFrame };
  return { window, owner, view, opened, contents, surface, prepare, layout, event };
}

test("only the owner's current, single-use blank presentation can be created", () => {
  const { surface, prepare, contents, owner, window } = fixture();
  const details = prepare();
  for (const edit of [{ url: "https://example.test/" }, { features: "fullscreen" }, { postBody: {} }, { frameName: "another" }])
    assert.equal(surface.opening({ ...details, ...edit }), undefined);
  const allow = surface.opening(details);
  assert.equal(allow.action, "allow");
  assert.equal(surface.opening(details), undefined);
  assert.equal(allow.createWindow({}), contents);
  assert.throws(() => allow.createWindow({}));
  assert.equal(contents.open({ url: "about:blank" }).action, "deny");
  for (const type of ["will-navigate", "will-frame-navigate", "will-redirect", "will-attach-webview"]) {
    let prevented = false;
    contents.emit(type, { preventDefault() { prevented = true; } });
    assert(prevented, type);
  }
  const next = prepare();
  assert(contents.closed);
  owner.mainFrame = {};
  assert.equal(surface.opening(next), undefined);
  assert.throws(() => surface.request({ action: "prepare", url: "about:blank" }));
  const superseded = surface.opening(prepare());
  const stale = surface.opening(prepare());
  assert.throws(() => superseded.createWindow({}));
  window.emit("closed");
  assert.equal(albumSurface(window), undefined);
  assert.throws(() => stale.createWindow({}));
});

test("only current visible album controls authorize one album command or the band's fixed link", async () => {
  const { window, owner, view, opened, contents, surface, prepare, layout, event } = fixture();
  surface.opening(prepare()).createWindow({});
  const stack = siblingStack(window);
  surface.input(event);
  layout();
  assert.equal(surface.consume("play"), false);
  assert.equal(contents.zoom, 1.25);
  assert.deepEqual(view.bounds, { x: 10, y: 15, width: 300, height: 400 });
  assert(stack.covers(view.bounds));
  for (const other of [{ ...event, senderFrame: {} }, { ...event, sender: owner }]) surface.input(other);
  assert.equal(surface.consume("play"), false);
  assert.equal(surface.ownsMedia(contents.id, event.senderFrame), true);
  assert.equal(surface.ownsMedia(contents.id, {}), false);
  surface.input(event);
  assert.equal(surface.consume("open"), false);
  assert.equal(surface.consume("toggle"), true);
  assert.equal(surface.consume("play"), false);
  surface.input(event);
  assert.equal(await surface.bandLink(event, "https://example.org/"), false);
  assert.equal(await surface.bandLink(event, "https://latent-heinzels.heinzel.team/"), true);
  const track = "https://latent-heinzels.com/stay-close-until-we-see-the-light/movie/3/";
  assert.equal(await surface.bandLink(event, track), false);
  surface.input(event);
  assert.equal(await surface.bandLink(event, track), true);
  assert.deepEqual(opened, ["https://latent-heinzels.heinzel.team/", track]);
  surface.input(event);
  window.focused = false;
  window.emit("blur");
  assert.equal(view.visible, true);
  assert(stack.covers(view.bounds));
  assert.equal(surface.consume("select"), false);
  contents.emit("input-event", {}, { type: "mouseDown" });
  window.focused = true;
  layout();
  assert.equal(surface.consume("select"), false);
  owner.emit("did-start-navigation", { isMainFrame: true, isSameDocument: false });
  assert.equal(surface.owns(event.sender, event.senderFrame), false);
  assert(contents.closed);
  assert.equal(stack.covers(view.bounds), false);
  assert.throws(layout);
});

test("the native album transfers keyboard focus only from the focused workspace and restores it on close", () => {
  const { surface, prepare, layout, contents, owner, window } = fixture();
  surface.opening(prepare()).createWindow({});
  layout({ takeFocus: true });
  assert.equal(contents.isFocused(), false, "Focus outside the workspace stays where it is");
  owner.focus();
  layout();
  assert.equal(owner.isFocused(), true, "Ordinary layout never takes focus");
  window.focused = false;
  layout({ takeFocus: true });
  assert.equal(owner.isFocused(), true);
  window.focused = true;
  layout({ takeFocus: true });
  assert.equal(contents.isFocused(), true);
  surface.request({ action: "close" });
  assert.equal(owner.isFocused(), true);
});
