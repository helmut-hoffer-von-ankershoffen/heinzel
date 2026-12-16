// The system share menu for a page of the built-in browser (ADR 0140): Electron has no Web Share, so a site's share
// button would fall back to its own panel. A tab of the person may ask for the macOS share menu with one public HTTPS
// address, right after the person's own input in that tab, one menu at a time. Nothing else crosses: no file, no
// text of the page, no other message. Every refusal answers "refused"; the page's navigator.share then rejects.
import { browserUrl } from "./mini-browser-policy.js";

/** The one channel a tab's share preload may invoke; registered on that tab's own contents only. */
export const SHARE_CHANNEL = "hz-guest-share";
/** The renderer argument that installs the navigator.share shim (guest-share-preload.cjs); only tabs get it. */
export const SHARE_ARGUMENT = "--hz-guest-share";
// A shared address is an ordinary page address; a title is a line, not a document.
export const MAX_SHARE_URL = 2048;
export const MAX_SHARE_TITLE = 300;
// The menu needs the press that asked for it; a page that keeps asking is not shown a menu again and again.
export const SHARE_GESTURE_MS = 5000;
export const SHARE_INTERVAL_MS = 1000;

const CONTROL = /[\u0000-\u001f\u007f-\u009f\u2028\u2029]/u;

/** The request's address, or null: exactly `url` and an optional `title`, both short strings, a public HTTPS address. */
export function shareRequest(payload, productOrigin) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload) || Object.getPrototypeOf(payload) !== Object.prototype)
    return null;
  const keys = Object.keys(payload);
  if (!keys.includes("url") || keys.some((key) => key !== "url" && key !== "title")) return null;
  const { url, title } = payload;
  if (typeof url !== "string" || url.length > MAX_SHARE_URL) return null;
  if (title !== undefined && (typeof title !== "string" || title.length > MAX_SHARE_TITLE || CONTROL.test(title))) return null;
  try {
    const href = browserUrl(url, productOrigin);
    return new URL(href).protocol === "https:" ? href : null;
  } catch { return null; }
}

/**
 * The handler of one tab's share channel. `allowed(event)` answers whether the tab may ask now (its own main frame, a
 * public HTTPS page, shown, selected, focused, the person's tab); `gesture.consume()` whether the person's own input
 * in it came just before. `show({ url })` opens the menu and resolves when it closes. Resolves to "shared" or "refused".
 */
export function createShareHandler({ allowed, gesture, show, productOrigin, busy, now = Date.now }) {
  let last = Number.NEGATIVE_INFINITY;
  return async (event, payload) => {
    let url = null;
    try {
      url = shareRequest(payload, productOrigin());
      // The press is used up by any request, so a refused one cannot be followed by a second try on the same press.
      const pressed = gesture.consume();
      if (!url || !pressed || busy.active || now() - last < SHARE_INTERVAL_MS || !allowed(event)) return "refused";
    } catch { return "refused"; }
    last = now();
    busy.active = true;
    try {
      await show({ url });
      return "shared";
    } catch { return "refused"; }
    finally { busy.active = false; }
  };
}
