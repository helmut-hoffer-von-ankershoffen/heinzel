/**
 * The identity websites see in the built-in browser: exactly the desktop Chrome of the same Chromium, with no
 * Electron or app token, so sites that only admit Chrome (music.youtube.com) treat the panel as Chrome.
 *
 * CHROMIUM_VERSION is the one shared constant: the Chromium of the locked Electron (ELECTRON_VERSION). The native
 * Mac app's browser pane (apple/App/BrowserIdentity.swift) uses its major version; tests bind both to it.
 */
export const ELECTRON_VERSION = "45.0.0";
export const CHROMIUM_VERSION = "156.0.8078.48";

// Chrome's reduced User-Agent: a frozen platform string and only the major version.
const PLATFORMS = {
  darwin: "Macintosh; Intel Mac OS X 10_15_7",
  win32: "Windows NT 10.0; Win64; x64",
  linux: "X11; Linux x86_64",
};
// Chrome's own GREASE brand for these versions.
const GREASE = { brand: "Not_A Brand", version: "24", full: "24.0.0.0" };

function versionOf(chrome) {
  const value = typeof chrome === "string" && /^\d{2,4}\.\d+\.\d+\.\d+$/.test(chrome) ? chrome : CHROMIUM_VERSION;
  return { full: value, major: value.split(".")[0] };
}

/** The matching desktop Chrome User-Agent for `platform`, from the running Chromium where it is known. */
export function chromeUserAgent(platform = process.platform, chrome = process.versions.chrome) {
  const { major } = versionOf(chrome);
  const system = PLATFORMS[platform] ?? PLATFORMS.linux;
  return `Mozilla/5.0 (${system}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${major}.0.0.0 Safari/537.36`;
}

/** The Sec-CH-UA brand lists Chrome sends, consistent with chromeUserAgent. */
export function chromeClientHints(chrome = process.versions.chrome) {
  const { full, major } = versionOf(chrome);
  const list = (pick) => [["Google Chrome", pick(major, full)], ["Chromium", pick(major, full)], [GREASE.brand, pick(GREASE.version, GREASE.full)]]
    .map(([brand, version]) => `"${brand}";v="${version}"`).join(", ");
  return { "sec-ch-ua": list((m) => m), "sec-ch-ua-full-version-list": list((_m, f) => f) };
}

/** Rewrite only the hints the request already carries: a hint the site did not ask for is never added. */
export function withChromeHints(headers, hints) {
  const next = { ...headers };
  for (const name of Object.keys(next)) {
    const wanted = hints[name.toLowerCase()];
    if (wanted) next[name] = wanted;
  }
  return next;
}

/** Give every guest of `session` the Chrome identity: the User-Agent header, navigator.userAgent and the hints. */
export function applyChromeIdentity(session, { platform = process.platform, chrome = process.versions.chrome } = {}) {
  session.setUserAgent(chromeUserAgent(platform, chrome));
  const hints = chromeClientHints(chrome);
  session.webRequest.onBeforeSendHeaders((details, callback) => {
    callback({ requestHeaders: withChromeHints(details.requestHeaders ?? {}, hints) });
  });
}
