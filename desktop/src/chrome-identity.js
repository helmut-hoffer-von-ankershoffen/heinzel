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
// Chrome's GREASE (components/embedder_support/user_agent_utils.cc): the seed is the major version.
const GREASE_CHARS = [" ", "(", ":", "-", ".", "/", ")", ";", "=", "?", "_"];
const GREASE_VERSIONS = ["8", "99", "24"];
const ORDERS = [[0, 1, 2], [0, 2, 1], [1, 0, 2], [1, 2, 0], [2, 0, 1], [2, 1, 0]];

function versionOf(chrome) {
  const value = typeof chrome === "string" && /^\d{2,4}\.\d+\.\d+\.\d+$/.test(chrome) ? chrome : CHROMIUM_VERSION;
  return { full: value, major: value.split(".")[0] };
}

/**
 * The brand lists desktop Chrome reports, in Chrome's order: `brands` (major versions, for Sec-CH-UA and
 * navigator.userAgentData.brands) and `fullVersionList` (for Sec-CH-UA-Full-Version-List).
 */
export function chromeBrands(chrome = process.versions.chrome) {
  const { full, major } = versionOf(chrome);
  const seed = Number(major);
  const grease = `Not${GREASE_CHARS[seed % 11]}A${GREASE_CHARS[(seed + 1) % 11]}Brand`;
  const greaseVersion = GREASE_VERSIONS[seed % 3];
  const order = ORDERS[seed % 6];
  const place = (entries) => {
    const list = [];
    entries.forEach((entry, index) => { list[order[index]] = entry; });
    return list;
  };
  return {
    brands: place([{ brand: grease, version: greaseVersion }, { brand: "Chromium", version: major }, { brand: "Google Chrome", version: major }]),
    fullVersionList: place([{ brand: grease, version: `${greaseVersion}.0.0.0` }, { brand: "Chromium", version: full }, { brand: "Google Chrome", version: full }]),
  };
}

/** The matching desktop Chrome User-Agent for `platform`, from the running Chromium where it is known. */
export function chromeUserAgent(platform = process.platform, chrome = process.versions.chrome) {
  const { major } = versionOf(chrome);
  const system = PLATFORMS[platform] ?? PLATFORMS.linux;
  return `Mozilla/5.0 (${system}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${major}.0.0.0 Safari/537.36`;
}

/** The Sec-CH-UA brand lists Chrome sends, consistent with chromeUserAgent and chromeBrands. */
export function chromeClientHints(chrome = process.versions.chrome) {
  const { brands, fullVersionList } = chromeBrands(chrome);
  const header = (list) => list.map(({ brand, version }) => `"${brand}";v="${version}"`).join(", ");
  return { "sec-ch-ua": header(brands), "sec-ch-ua-full-version-list": header(fullVersionList) };
}

/** The guest renderer argument that carries the brand lists to chrome-brands-preload.cjs. */
export const BRANDS_ARGUMENT = "--hz-chrome-brands=";

export function chromeBrandsArgument(chrome = process.versions.chrome) {
  return BRANDS_ARGUMENT + Buffer.from(JSON.stringify(chromeBrands(chrome))).toString("base64");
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

/** The frame preload that gives navigator.userAgentData the same brands; it exposes nothing to the page. */
export const BRANDS_PRELOAD = new URL("./chrome-brands-preload.cjs", import.meta.url);

/**
 * Give every guest of `session` the Chrome identity: the User-Agent header and navigator.userAgent, the Sec-CH-UA
 * hints and, in each frame whose renderer carries chromeBrandsArgument(), navigator.userAgentData's brands.
 */
export function applyChromeIdentity(session, { platform = process.platform, chrome = process.versions.chrome, preload } = {}) {
  session.setUserAgent(chromeUserAgent(platform, chrome));
  if (preload) session.registerPreloadScript({ type: "frame", filePath: preload });
  const hints = chromeClientHints(chrome);
  session.webRequest.onBeforeSendHeaders((details, callback) => {
    callback({ requestHeaders: withChromeHints(details.requestHeaders ?? {}, hints) });
  });
}
