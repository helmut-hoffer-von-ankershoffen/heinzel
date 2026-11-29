// Settings → Team on a phone, against a real server: a stored team layer that is not installed stays shown and
// selected after load, a change of another setting is saved, and after a reload the layer is still what was stored.
// It prints what the page showed, as JSON, for the test to compare with the configuration file.
import assert from "node:assert/strict";
import { chromium, webkit } from "playwright-core";

const url = new URL(process.argv[2]);
const [, , , engine, shots] = process.argv;
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const context = await browser.newContext({
  serviceWorkers: "block",
  viewport: { width: 390, height: 844 },
  hasTouch: true,
  isMobile: engine !== "firefox",
});
const page = await context.newPage();
const layer = () => page.getByRole("combobox", { name: "Team layer", exact: true });

async function openTeam() {
  const team = new URL(url); // keeps the session token in the fragment
  team.search = "?settings=team";
  // A fresh document each time: the app drops `#token=`, so going to it from the app would not reload.
  await page.goto("about:blank");
  await page.goto(team.href);
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 30000 });
  await layer().waitFor({ timeout: 15000 });
}

/** The layer select's value and the text of its selected option, read in one render. */
const shown = () =>
  layer().evaluate((select) => ({ value: select.value, text: select.selectedOptions[0]?.textContent ?? "" }));

try {
  await openTeam();
  const before = await shown();
  assert.equal(before.value, "gone-layer", "the stored layer is selected, not the first one offered");
  assert.equal(before.text, "gone-layer (not offered)", "marked, so nobody takes it for an installed one");
  // The installed layer is offered beside it.
  await page.getByRole("option", { name: /^acme/ }).first().waitFor({ state: "attached" });
  // The select fits the phone's width.
  const box = await layer().boundingBox();
  assert.ok(box && box.x >= 0 && box.x + box.width <= 390, `the select fits the phone: ${JSON.stringify(box)}`);
  await layer().scrollIntoViewIfNeeded();
  if (shots) await page.screenshot({ path: `${shots}/settings-unlisted-${engine}.png` });

  // Another setting on the page, saved at once (it is live).
  const short = page.getByRole("textbox", { name: "Team short name", exact: true });
  await short.fill("PX");
  const written = page.waitForResponse((response) => response.url().includes("/system/config/set"), { timeout: 15000 });
  await short.press("Enter");
  assert.ok((await written).ok(), "the short name is saved");

  await openTeam();
  const after = await shown();
  assert.equal(after.value, "gone-layer", "a reload still shows the stored layer");
  assert.equal(await page.getByRole("textbox", { name: "Team short name", exact: true }).inputValue(), "PX");
  console.log(JSON.stringify({ before, after }));
} catch (error) {
  if (shots) await page.screenshot({ path: `${shots}/settings-unlisted-${engine}-failed.png`, fullPage: true });
  throw error;
} finally {
  await browser.close();
}
