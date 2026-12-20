import { isIP } from "node:net";
import { LOCAL_NAME } from "./mini-browser-network.js";
import { isOwnedUiNavigation } from "./ui-navigation.js";

/** The address rules: public HTTPS, `limit` characters at most, never credentials or local service routes. */
function publicUrl(value, productOrigin, { limit, schemes }) {
  if (typeof value !== "string" || value.length > limit || /[\u0000-\u0020\u007f]/u.test(value))
    throw new Error("Enter a public HTTPS address without credentials.");
  const url = new URL(value);
  const host = url.hostname.replace(/^\[|\]$/g, "").toLowerCase();
  // Literal addresses and local DNS suffixes are deliberately outside this first browser surface.
  if (!schemes.includes(url.protocol) || (url.port && url.port !== "443") || url.username || url.password || url.origin === productOrigin ||
      isIP(host) || !host.includes(".") || host.endsWith(".") ||
      LOCAL_NAME.test(host))
    throw new Error("Enter a public HTTPS address without credentials.");
  return url.href;
}

/** Admit HTTPS destinations, never credentials, local service routes or external protocol handlers. */
export function browserUrl(value, productOrigin) {
  return publicUrl(value, productOrigin, { limit: 4096, schemes: ["https:"] });
}

/** Chromium's own PDF viewer: a document the page loaded is shown in a frame of this built-in extension. */
export const PDF_VIEWER = "chrome-extension://mhjfbmdgcfjbbpaeojofohoefgiehjai/";
/** A request a page makes (not an address the person types): long query strings and WebSockets are ordinary there. */
export const MAX_REQUEST_URL = 32768;

/** True for the PDF viewer's frame address; nothing else of the extension scheme is a destination. */
export const pdfViewerFrame = (value) => typeof value === "string" && value.length <= MAX_REQUEST_URL &&
  value.startsWith(PDF_VIEWER) && !/[\u0000-\u0020\u007f]/u.test(value);

/**
 * What a guest's page may request: the rules of an address, also over `wss:` (through the same CONNECT broker) and
 * with long query strings, as image, script and tracking URLs have. Top-level and frame navigations still use `browserUrl`.
 */
export function requestUrl(value, productOrigin) {
  if (pdfViewerFrame(value)) return value;
  return publicUrl(value, productOrigin, { limit: MAX_REQUEST_URL, schemes: ["https:", "wss:"] });
}

/** Only the currently owned product document may control native browser surfaces. */
export function browserOwner(event, { windows, fromWebContents, connection }) {
  const window = fromWebContents(event.sender);
  const frame = event.senderFrame;
  const main = event.sender.isDestroyed() ? null : event.sender.mainFrame;
  if (!window || !windows.has(window) || window.isDestroyed() || !frame || !main ||
      frame.isDestroyed() || main.isDestroyed() || frame.detached ||
      frame.processId !== main.processId || frame.frameToken !== main.frameToken ||
      !isOwnedUiNavigation(frame.url, connection())) throw new Error("Unknown window or frame.");
  return window;
}

/** True when an object has exactly these own keys, in any order; no sort, so no locale or code-unit ordering question. */
export function hasExactKeys(value, expected) {
  const keys = Object.keys(value);
  return keys.length === expected.length && expected.every((key) => Object.hasOwn(value, key));
}

/** Reject rather than clamp off-window rectangles; DOM geometry is not permission to cover other windows. */
export function browserBounds(value, size) {
  if (!value || typeof value !== "object" || !hasExactKeys(value, ["height", "width", "x", "y"]) ||
      ![value.x, value.y, value.width, value.height].every(Number.isSafeInteger) ||
      value.x < 0 || value.y < 0 || value.width < 1 || value.height < 1 ||
      value.x + value.width > size[0] || value.y + value.height > size[1])
    throw new Error("Browser panel geometry is unavailable.");
  return { x: value.x, y: value.y, width: value.width, height: value.height };
}

/** Convert both edges from workspace CSS pixels to host coordinates, including fractional zoom. */
export function surfaceBounds(rect, window, zoom) {
  const size = window.getContentSize();
  const css = browserBounds(rect, size.map((n) => n / zoom));
  const x = Math.round(css.x * zoom), y = Math.round(css.y * zoom);
  return browserBounds({ x, y, width: Math.round((css.x + css.width) * zoom) - x,
    height: Math.round((css.y + css.height) * zoom) - y }, size);
}

export function containsBounds(outer, inner) {
  return outer && inner && outer.x <= inner.x && outer.y <= inner.y &&
    outer.x + outer.width >= inner.x + inner.width && outer.y + outer.height >= inner.y + inner.height;
}

/** A bounded view snapshot; it never includes a page address or contents. */
export function nativeSurfaceDiagnostics(window, guest, { browser = false, shown = false } = {}) {
  const focused = window.isFocused();
  if (!guest) return { focused, visible: null, status: "empty", reason: "no guest" };
  let visible = null;
  if (!guest.view.webContents.isDestroyed()) visible = guest.view.getVisible();
  let reason = "unknown";
  if (!focused) reason = "unfocused";
  else if (guest.status === "unavailable") reason = "unavailable";
  else if (browser && guest.blank) reason = "blank";
  else if (browser && !shown) reason = "hidden by frontend";
  else if (visible === true) reason = "draw-enabled";
  else if (!browser && visible === false) reason = "hidden";
  return { focused, visible, status: guest.status ?? "empty", reason };
}
