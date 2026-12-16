// The share preload of the built-in browser's tabs (ADR 0140), registered on the website partition next to the brands
// preload. Electron has no Web Share, so a site's share button would fall back to its own panel. Only in a top-level
// page of a tab whose renderer carries --hz-guest-share (macOS tabs of the person's browser, never the media player)
// it gives the page navigator.share and navigator.canShare for one address: the page's title and URL go to main over
// one channel, which checks everything again and opens the system share menu. Files and text are never sent; the
// page sees no Electron object, only these two functions. Nothing else is exposed or sent.
"use strict";

const ARGUMENT = "--hz-guest-share";
const CHANNEL = "hz-guest-share";

/** Runs in the page's own world, before its scripts. `send({ url, title })` resolves to "shared" or "refused". */
function installShare(send) {
  const nav = globalThis.navigator;
  const { self, top } = globalThis;
  if (!nav || typeof nav.share === "function" || !self || self !== top) return;
  const address = (data) => {
    if (!data || typeof data !== "object") return null;
    if (data.files !== undefined && data.files !== null && data.files.length !== 0) return null;
    if (typeof data.url !== "string") return null;
    try {
      const url = new URL(data.url, globalThis.location.href);
      return url.protocol === "https:" ? url.href : null;
    } catch { return null; }
  };
  let pending = false;
  const canShare = function canShare(data) { return address(data) !== null; };
  const share = function share(data) {
    const url = address(data);
    if (!url) return Promise.reject(new TypeError("Only an https address can be shared here."));
    if (pending) return Promise.reject(new DOMException("A share is already open.", "InvalidStateError"));
    if (nav.userActivation && !nav.userActivation.isActive)
      return Promise.reject(new DOMException("Sharing needs a click.", "NotAllowedError"));
    const title = typeof data.title === "string" ? data.title : undefined;
    pending = true;
    return Promise.resolve(send(title === undefined ? { url } : { url, title })).then((answer) => {
      pending = false;
      if (answer !== "shared") throw new DOMException("Sharing was refused.", "NotAllowedError");
    }, () => {
      pending = false;
      throw new DOMException("Sharing was refused.", "NotAllowedError");
    });
  };
  for (const [name, value] of [["share", share], ["canShare", canShare]])
    Object.defineProperty(nav, name, { configurable: true, enumerable: true, writable: true, value });
}

/** What may leave the preload: the address and an optional title as plain short strings, nothing else of the page. */
function outgoing(payload) {
  const url = typeof payload?.url === "string" && payload.url.length <= 2048 ? payload.url : null;
  if (!url) return null;
  const title = payload.title;
  return typeof title === "string" && title.length <= 300 ? { url, title } : { url };
}

module.exports = { ARGUMENT, CHANNEL, installShare, outgoing };

let electron = null;
try { electron = require("electron"); } catch { /* not in a renderer */ }
const argv = globalThis.process?.argv;
/** True in a top-level document (the page is its own top window), never in an embed. */
const topLevel = () => Boolean(globalThis.self) && globalThis.self === globalThis.top;
if (Array.isArray(argv) && argv.includes(ARGUMENT) && topLevel() &&
    typeof electron?.contextBridge?.executeInMainWorld === "function" && typeof electron?.ipcRenderer?.invoke === "function") {
  const { ipcRenderer } = electron;
  const send = (payload) => {
    const message = outgoing(payload);
    return message ? ipcRenderer.invoke(CHANNEL, message).then((answer) => (answer === "shared" ? "shared" : "refused"), () => "refused")
      : Promise.resolve("refused");
  };
  electron.contextBridge.executeInMainWorld({ func: installShare, args: [send] });
}
