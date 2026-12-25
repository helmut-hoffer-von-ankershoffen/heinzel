import { isOwnedUiNavigation } from "./ui-navigation.js";

const BAND_PAGES = ["https://latent-heinzels.heinzel.team/", "https://latent-heinzels.com/", "https://hard-felt.com/"];
/** The second album's page and the numbered page of each of its tracks. */
export const albumPage = url =>
  /^https:\/\/latent-heinzels\.com\/stay-close-until-we-see-the-light\/(?:movie\/(?:[1-9]|1[0-4])\/)?$/.test(url);

/** Only canonical captures, YouTube watch identities, the album credit and album pages can leave through this handoff. */
export function publicMediaUrl(target) {
  if (typeof target !== "string" || target.length > 1024) return null;
  try {
    const url = new URL(target);
    if (url.href !== target || url.protocol !== "https:" || url.username || url.password || url.port || url.hash) return null;
    if (BAND_PAGES.includes(target) || albumPage(target)) return target;
    const video = /^\?v=([A-Za-z0-9_-]{11})$/.exec(url.search);
    if (url.hostname === "www.youtube.com" && url.pathname === "/watch" && video) {
      const watch = new URL("https://www.youtube.com/watch");
      watch.searchParams.set("v", video[1]);
      return watch.href;
    }
    if (url.hostname !== "raw.githubusercontent.com" || url.search) return null;
    const path = url.pathname.slice(1);
    if (!/^[A-Za-z0-9_./-]+$/.test(path) || path.split("/").some((part) => !part || part === "." || part === "..")) return null;
    if (!/^[A-Za-z0-9_-][A-Za-z0-9_.-]*\/[A-Za-z0-9_-][A-Za-z0-9_.-]*\/[a-f0-9]{40}\/.+\.(png|jpg|webp)$/.test(path)) return null;
    // Construct the outgoing URL with its own fixed authority; the renderer supplies only the validated path.
    const raster = new URL("https://raw.githubusercontent.com/");
    raster.pathname = "/" + path;
    return raster.href;
  } catch {
    return null;
  }
}

/** True only for IPC from the current owned main frame of a live product window. */
export function isOwnedMainFrame(event, { windows, fromWebContents, connection }) {
  const window = fromWebContents(event.sender);
  const frame = event.senderFrame;
  const main = event.sender.isDestroyed() ? null : event.sender.mainFrame;
  return Boolean(window && windows.has(window) && !window.isDestroyed() && frame && main &&
    !frame.isDestroyed() && !main.isDestroyed() && !frame.detached &&
    frame.processId === main.processId && frame.frameToken === main.frameToken &&
    isOwnedUiNavigation(frame.url, connection()));
}

/** The page has no opening API; the isolated preload sends only trusted, activated link clicks here. */
export function createPublicMediaHandler({ windows, fromWebContents, connection, openExternal }) {
  return async (event, target) => {
    try {
      if (!isOwnedMainFrame(event, { windows, fromWebContents, connection })) return false;
      const checked = publicMediaUrl(target);
      if (!checked) return false;
      await openExternal(checked);
      return true;
    } catch {
      return false;
    }
  };
}
