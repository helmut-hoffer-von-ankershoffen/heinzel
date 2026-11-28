// The Chrome sign-in import end to end against a real `hz ui` (ADR 0173): Settings > Browser, the dry run's sites,
// per-site ticks, Import, the cookies arriving in the desktop's store through the real bridge client, and Remove.
// The desktop end is the app's own bridge and cookie code with an in-memory cookie store; no Chrome, no Keychain.
// Usage: BRIDGE_TOKEN=... node e2e/chrome-cookies.mjs URL SCREENSHOT_DIR
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";
import { BridgeError } from "../../desktop/src/browser-agent.js";
import { createBrowserBridge } from "../../desktop/src/browser-bridge.js";
import { createCookieImport, withCookieImport } from "../../desktop/src/cookie-import.js";

const byCodeUnit = (a, b) => (a < b ? -1 : a > b ? 1 : 0); // a bare sort, spelled out: never locale order

const [url, shots] = process.argv.slice(2);
const token = process.env.BRIDGE_TOKEN;
const secrets = (process.env.SECRETS ?? "").split(",").filter(Boolean);
if (!url || !shots || !token) throw new Error("Usage: BRIDGE_TOKEN=... node e2e/chrome-cookies.mjs URL SCREENSHOT_DIR");
mkdirSync(shots, { recursive: true });
const origin = new URL(url).origin;

const kept = new Map();
const asked = [];
const store = {
  async set(details) {
    kept.set(`${details.url}|${details.name}`, details);
  },
  async remove(address, name) {
    kept.delete(`${address}|${name}`);
  },
};
const bridge = createBrowserBridge({
  connection: () => ({ origin, token: "" }),
  token,
  engine: withCookieImport(
    {
      handle: () => {
        throw new BridgeError("invalid", "No tabs in this journey.");
      },
    },
    // The desktop's native dialog: the journey's person clicks the second button and the dialog's text is kept.
    createCookieImport({
      cookies: () => store,
      ask: async (options) => {
        asked.push(options);
        return true;
      },
    }),
  ),
  listen: () => () => {},
});
bridge.start();
const deadline = Date.now() + 15_000;
while (!bridge.connected()) {
  if (Date.now() > deadline) throw new Error("The desktop bridge did not connect.");
  await new Promise((resolve) => setTimeout(resolve, 100));
}

const browser = await chromium.launch({ headless: true });
const result = {};
try {
  const context = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 860 } });
  const page = await context.newPage();
  const bodies = [];
  page.on("response", async (response) => {
    if (new URL(response.url()).pathname.startsWith("/api/")) bodies.push(await response.text().catch(() => ""));
  });
  const address = new URL(url);
  await page.goto(`${address.origin}/?settings=browser${address.hash}`);
  const section = page.getByRole("region", { name: "Sign-ins from Chrome" });
  await section.getByText("No Chrome sign-ins imported").waitFor({ timeout: 20_000 });
  await section.getByRole("button", { name: "Import from Chrome…" }).click();
  const dialog = page.getByRole("dialog", { name: "Import sign-ins from Chrome" });
  await dialog.getByText("example.org", { exact: true }).waitFor();
  const boxes = dialog.getByRole("checkbox");
  result.sites = await dialog.getByRole("listitem").allTextContents();
  result.tickedAtStart = (await Promise.all((await boxes.all()).map((box) => box.isChecked()))).filter(Boolean).length;
  await dialog.getByRole("button", { name: "Select all without a badge" }).click();
  await dialog.getByText("2 of 4 selected").waitFor();
  assert.equal(await dialog.getByRole("checkbox", { name: /google\.com/ }).isChecked(), false);
  assert.equal(await dialog.getByRole("checkbox", { name: /mybank\.de/ }).isChecked(), false);
  await page.screenshot({ path: join(shots, "chrome-import-dialog.png") });
  await dialog.getByRole("button", { name: "Import" }).click();
  await section
    .getByText("Imported 4 cookies for 2 sites")
    .waitFor({ timeout: 20_000 })
    .catch(async (error) => {
      const alert = [
        ...(await page.getByRole("alert").allTextContents()),
        await section.textContent(),
        await page.getByRole("dialog").allTextContents(),
      ];
      throw new Error(`Import did not finish: ${JSON.stringify(alert)}; ${error.message.split("\n")[0]}`);
    });
  await section.getByText("2 sites imported from Chrome").waitFor();
  await page.screenshot({ path: join(shots, "chrome-import-done.png") });
  result.stored = [...kept.values()]
    .map(({ value, ...rest }) => ({ ...rest, value: secrets.includes(value) }))
    .sort((a, b) => a.name.localeCompare(b.name));
  await section.getByRole("button", { name: "Remove example.org" }).click();
  await section.getByText("Removed the cookies imported for example.org from the built-in browser").waitFor();
  await section.getByText("1 site imported from Chrome").waitFor();
  result.afterRemove = [...kept.values()].map((cookie) => cookie.name).sort(byCodeUnit);
  result.dialogs = asked.map((options) => ({
    message: options.message,
    buttons: options.buttons,
    detail: options.detail,
  }));
  const html = await page.content();
  result.leaked = secrets.filter((secret) => html.includes(secret) || bodies.some((body) => body.includes(secret)));
  result.apiAnswers = bodies.length;
} finally {
  await browser.close();
  bridge.stop();
}
process.stdout.write(`${JSON.stringify(result)}\n`);
