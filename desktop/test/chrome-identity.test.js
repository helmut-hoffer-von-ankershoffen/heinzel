import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { createRequire } from "node:module";
import { BRANDS_ARGUMENT, CHROMIUM_VERSION, ELECTRON_VERSION, applyChromeIdentity, chromeBrands, chromeBrandsArgument, chromeClientHints, chromeUserAgent, withChromeHints } from "../src/chrome-identity.js";

const require = createRequire(import.meta.url);

const root = new URL("../../", import.meta.url);

test("the browser identity is the matching desktop Chrome with no Electron or app token", () => {
  for (const [platform, system] of [["darwin", "Macintosh; Intel Mac OS X 10_15_7"], ["win32", "Windows NT 10.0; Win64; x64"], ["linux", "X11; Linux x86_64"]]) {
    const agent = chromeUserAgent(platform, "156.0.8078.48");
    assert.equal(agent, `Mozilla/5.0 (${system}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36`);
    assert.doesNotMatch(agent, /Electron|Heinzel|heinzel/);
  }
  // Without a known Chromium (plain Node), the shared constant decides.
  assert.match(chromeUserAgent("darwin", undefined), new RegExp(`Chrome/${CHROMIUM_VERSION.split(".")[0]}\\.0\\.0\\.0 `));
  assert.match(chromeUserAgent("darwin", "not a version"), / Chrome\/156\.0\.0\.0 /);
});

test("the shared Chromium constant follows the locked Electron and the native Mac pane", () => {
  const desktop = JSON.parse(readFileSync(new URL("desktop/package.json", root), "utf8"));
  const pinned = desktop.devDependencies?.electron ?? desktop.dependencies?.electron;
  assert.equal(pinned, ELECTRON_VERSION, "update CHROMIUM_VERSION with the Electron version");
  const swift = readFileSync(new URL("apple/App/BrowserIdentity.swift", root), "utf8");
  assert.match(swift, new RegExp(`static let chromeMajor = ${CHROMIUM_VERSION.split(".")[0]}\\b`));
});

test("brands follow Chrome's own GREASE and order for the major version", () => {
  // Chrome 130 sends exactly this (public Sec-CH-UA of desktop Chrome 130).
  assert.equal(chromeClientHints("130.0.6723.92")["sec-ch-ua"], '"Chromium";v="130", "Google Chrome";v="130", "Not?A_Brand";v="99"');
  assert.deepEqual(chromeBrands("156.0.8078.48"), {
    brands: [{ brand: "Not:A-Brand", version: "8" }, { brand: "Chromium", version: "156" }, { brand: "Google Chrome", version: "156" }],
    fullVersionList: [{ brand: "Not:A-Brand", version: "8.0.0.0" }, { brand: "Chromium", version: "156.0.8078.48" },
      { brand: "Google Chrome", version: "156.0.8078.48" }],
  });
  assert.deepEqual(chromeClientHints("156.0.8078.48"), {
    "sec-ch-ua": '"Not:A-Brand";v="8", "Chromium";v="156", "Google Chrome";v="156"',
    "sec-ch-ua-full-version-list": '"Not:A-Brand";v="8.0.0.0", "Chromium";v="156.0.8078.48", "Google Chrome";v="156.0.8078.48"',
  });
  const sent = { "User-Agent": "kept", "sec-ch-ua": '"Chromium";v="156", "Not.A/Brand";v="99"', "Sec-CH-UA-Mobile": "?0" };
  const rewritten = withChromeHints(sent, chromeClientHints("156.0.8078.48"));
  assert.equal(rewritten["sec-ch-ua"], '"Not:A-Brand";v="8", "Chromium";v="156", "Google Chrome";v="156"');
  assert.equal(rewritten["Sec-CH-UA-Mobile"], "?0");
  assert.equal(rewritten["User-Agent"], "kept");
  assert.equal("sec-ch-ua-full-version-list" in rewritten, false, "a hint the site did not ask for is not added");
});

test("the frame preload gives navigator.userAgentData the same brands and exposes nothing", async () => {
  const { brandsFrom, installBrands } = require("../src/chrome-brands-preload.cjs");
  const argument = chromeBrandsArgument("156.0.8078.48");
  assert.ok(argument.startsWith(BRANDS_ARGUMENT));
  const data = brandsFrom(["electron", argument]);
  assert.deepEqual(data, chromeBrands("156.0.8078.48"));
  for (const bad of [[], [BRANDS_ARGUMENT + "%%%"], [BRANDS_ARGUMENT + btoa(JSON.stringify({ brands: [] }))],
    [BRANDS_ARGUMENT + btoa(JSON.stringify({ ...data, brands: [{ brand: "x\n", version: "1" }, ...data.brands.slice(1)] }))]]) {
    assert.equal(brandsFrom(bad), null);
  }
  // Chromium's NavigatorUAData as Electron reports it: no Google Chrome brand.
  const electronBrands = [{ brand: "Chromium", version: "156" }, { brand: "Not.A/Brand", version: "99" }];
  class NavigatorUAData {
    get brands() { return electronBrands; }
    get mobile() { return false; }
    get platform() { return "macOS"; }
    async getHighEntropyValues(hints) {
      const values = { brands: electronBrands, mobile: false, platform: "macOS" };
      if (hints.includes("fullVersionList")) values.fullVersionList = electronBrands;
      if (hints.includes("architecture")) values.architecture = "arm";
      return values;
    }
    toJSON() { return { brands: this.brands, mobile: false, platform: "macOS" }; }
  }
  const previous = globalThis.NavigatorUAData;
  globalThis.NavigatorUAData = NavigatorUAData;
  try {
    installBrands(data);
    const agent = new NavigatorUAData();
    assert.deepEqual(agent.brands, data.brands);
    assert.ok(agent.brands.some(({ brand }) => brand === "Google Chrome"));
    assert.ok(!JSON.stringify(agent.brands).includes("Electron"));
    assert.throws(() => { agent.brands[0].brand = "changed"; }, TypeError);
    const high = await agent.getHighEntropyValues(["fullVersionList", "architecture"]);
    assert.deepEqual(high.fullVersionList, data.fullVersionList);
    assert.deepEqual(high.brands, data.brands);
    assert.equal(high.architecture, "arm");
    assert.equal("fullVersionList" in await agent.getHighEntropyValues([]), false);
    assert.deepEqual(agent.toJSON(), { brands: data.brands, mobile: false, platform: "macOS" });
  } finally {
    globalThis.NavigatorUAData = previous;
  }
  // Without NavigatorUAData (not a secure context) nothing happens.
  delete globalThis.NavigatorUAData;
  installBrands(data);
  if (previous) globalThis.NavigatorUAData = previous;
  const source = readFileSync(new URL("src/chrome-brands-preload.cjs", new URL("../", import.meta.url)), "utf8");
  assert.doesNotMatch(source, /exposeInMainWorld|ipcRenderer|sendSync|postMessage/);
});

test("the session gets the Chrome User-Agent and every request's hints are rewritten", () => {
  let agent, handler;
  const preloads = [];
  applyChromeIdentity({ setUserAgent: (value) => { agent = value; }, registerPreloadScript: (script) => preloads.push(script),
    webRequest: { onBeforeSendHeaders: (fn) => { handler = fn; } } },
  { platform: "darwin", chrome: "156.0.8078.48", preload: "/fixture/chrome-brands-preload.cjs" });
  assert.equal(agent, chromeUserAgent("darwin", "156.0.8078.48"));
  assert.deepEqual(preloads, [{ type: "frame", filePath: "/fixture/chrome-brands-preload.cjs" }]);
  let result;
  handler({ requestHeaders: { "Sec-CH-UA": '"Chromium";v="156"' } }, (value) => { result = value; });
  assert.deepEqual(result, { requestHeaders: { "Sec-CH-UA": '"Not:A-Brand";v="8", "Chromium";v="156", "Google Chrome";v="156"' } });
  handler({}, (value) => { result = value; });
  assert.deepEqual(result, { requestHeaders: {} });
});
