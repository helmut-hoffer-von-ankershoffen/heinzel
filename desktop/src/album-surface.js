// The workspace keeps its album DOM and React handlers. This clipped sibling presents that same subtree
// above the website. Only the current local workspace can request a single-use blank presentation view.
import { randomUUID } from "node:crypto";
import { createUserActivation, grantOnNativeInput } from "./ui-navigation.js";
import { hasExactKeys, surfaceBounds } from "./mini-browser-policy.js";
import { albumPage } from "./public-media.js";
import { siblingStack } from "./sibling-stack.js";

const panes = new WeakMap();
const ACTIONS = new Set(["play", "toggle", "next", "previous", "repeat", "select", "cover", "seek",
  "pauseDownload", "resumeDownload", "cancelDownload", "band"]);
export const albumSurface = window => window && panes.get(window);

export function createAlbumSurface({ window, createView, openExternal }) {
  const owner = window.webContents, stack = siblingStack(window);
  let name, expires, allowedFrame, pane, closed = false, generation = 0;
  function hide() {
    if (!pane) return;
    pane.shown = false;
    pane.gesture.consume();
    stack.playerCover(pane.view, null);
    if (!window.isDestroyed()) pane.view.setVisible(false);
  }
  function release(restoreFocus = false) {
    generation++;
    name = allowedFrame = undefined;
    if (!pane) return;
    if (restoreFocus && !window.isDestroyed() && window.isFocused() && !owner.isDestroyed() &&
        !pane.contents.isDestroyed() && pane.contents.isFocused()) owner.focus();
    hide();
    const previous = pane;
    pane = null;
    stack.release(previous.view);
    if (!previous.contents.isDestroyed()) previous.contents.close({ waitForBeforeUnload: false });
  }
  const onNavigation = e => { if (e.isMainFrame && !e.isSameDocument) release(); };
  const clearGesture = () => pane?.gesture.consume();
  function close() {
    closed = true;
    release();
    owner.off("did-start-navigation", onNavigation);
    window.off("blur", clearGesture);
    panes.delete(window);
  }
  window.once("closed", close);
  window.on("blur", clearGesture);
  owner.on("did-start-navigation", onNavigation);
  const api = {
    request(request) {
      const fields = request?.action === "layout" ? ["action", "bounds"] : ["action"];
      if (request?.action === "layout" && request.takeFocus === true) fields.push("takeFocus");
      if (closed || !request || !hasExactKeys(request, fields)) throw new Error("Album surface unavailable.");
      if (request.action === "prepare") {
        release();
        name = "hz-album-" + randomUUID();
        expires = Date.now() + 3000;
        allowedFrame = owner.mainFrame;
        return name;
      }
      if (request.action === "close") { release(true); return; }
      if (request.action !== "layout" || !pane) throw new Error("Album surface unavailable.");
      try {
        const zoom = owner.getZoomFactor();
        const bounds = surfaceBounds(request.bounds, window, zoom);
        pane.contents.setZoomFactor(zoom);
        pane.view.setBounds(bounds);
        pane.view.setVisible(true);
        pane.shown = true;
        stack.playerCover(pane.view, bounds);
        if (request.takeFocus && window.isFocused() && owner.isFocused()) pane.contents.focus();
      } catch (error) { hide(); throw error; }
    },
    opening(details) {
      if (closed || !name || owner.isDestroyed() || allowedFrame !== owner.mainFrame || details.frameName !== name || details.url !== "about:blank" ||
          details.postBody || details.features || Date.now() > expires) return;
      const frame = allowedFrame, openingGeneration = generation;
      name = allowedFrame = undefined;
      return { action: "allow", createWindow(options) {
        if (closed || pane || generation !== openingGeneration || owner.isDestroyed() || owner.mainFrame !== frame) throw new Error("Album document changed.");
        const view = createView(options), contents = view.webContents;
        const gesture = createUserActivation();
        grantOnNativeInput(contents, { grant: () => { if (pane?.view === view && pane.shown && window.isFocused()) gesture.grant(); } });
        const created = pane = { view, contents, gesture, shown: false };
        view.setVisible(false);
        stack.attach(view, "chrome");
        contents.setWindowOpenHandler(() => ({ action: "deny" }));
        for (const event of ["will-navigate", "will-frame-navigate", "will-redirect", "will-attach-webview"])
          contents.on(event, e => e.preventDefault());
        contents.once("render-process-gone", () => { if (pane === created) release(); });
        contents.once("destroyed", () => { if (pane === created) release(); });
        return contents;
      } };
    },
    owns(sender, frame) {
      return Boolean(pane && pane.contents === sender && !sender.isDestroyed() && frame && frame === sender.mainFrame &&
        !frame.isDestroyed() && !frame.detached && frame.url === "about:blank");
    },
    ownsMedia(id, frame) { return pane && pane.contents.id === id && api.owns(pane.contents, frame); },
    // The local album view can authorize one album command. It never grants the workspace a general activation.
    input(event) { if (pane?.shown && window.isFocused() && api.owns(event.sender, event.senderFrame)) pane.gesture.grant("frame"); },
    consume(action) {
      return ACTIONS.has(action) &&
        Boolean(pane?.shown && window.isFocused() && pane.gesture.consume());
    },
    async bandLink(event, url) {
      if ((url !== "https://latent-heinzels.heinzel.team/" && !albumPage(url)) || !api.owns(event.sender, event.senderFrame) || !api.consume("band")) return false;
      await openExternal(url);
      return true;
    },
  };
  panes.set(window, api);
  return api;
}
