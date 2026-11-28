import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { CHROMIUM_VERSION, ELECTRON_VERSION, applyChromeIdentity, chromeClientHints, chromeUserAgent, withChromeHints } from "../src/chrome-identity.js";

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

test("client hints name Google Chrome, Chromium and the GREASE brand with the same versions", () => {
  assert.deepEqual(chromeClientHints("156.0.8078.48"), {
    "sec-ch-ua": '"Google Chrome";v="156", "Chromium";v="156", "Not_A Brand";v="24"',
    "sec-ch-ua-full-version-list": '"Google Chrome";v="156.0.8078.48", "Chromium";v="156.0.8078.48", "Not_A Brand";v="24.0.0.0"',
  });
  const sent = { "User-Agent": "kept", "sec-ch-ua": '"Chromium";v="156", "Not.A/Brand";v="99"', "Sec-CH-UA-Mobile": "?0" };
  const rewritten = withChromeHints(sent, chromeClientHints("156.0.8078.48"));
  assert.equal(rewritten["sec-ch-ua"], '"Google Chrome";v="156", "Chromium";v="156", "Not_A Brand";v="24"');
  assert.equal(rewritten["Sec-CH-UA-Mobile"], "?0");
  assert.equal(rewritten["User-Agent"], "kept");
  assert.equal("sec-ch-ua-full-version-list" in rewritten, false, "a hint the site did not ask for is not added");
});

test("the session gets the Chrome User-Agent and every request's hints are rewritten", () => {
  let agent, handler;
  applyChromeIdentity({ setUserAgent: (value) => { agent = value; }, webRequest: { onBeforeSendHeaders: (fn) => { handler = fn; } } },
    { platform: "darwin", chrome: "156.0.8078.48" });
  assert.equal(agent, chromeUserAgent("darwin", "156.0.8078.48"));
  let result;
  handler({ requestHeaders: { "Sec-CH-UA": '"Chromium";v="156"' } }, (value) => { result = value; });
  assert.deepEqual(result, { requestHeaders: { "Sec-CH-UA": '"Google Chrome";v="156", "Chromium";v="156", "Not_A Brand";v="24"' } });
  handler({}, (value) => { result = value; });
  assert.deepEqual(result, { requestHeaders: {} });
});
