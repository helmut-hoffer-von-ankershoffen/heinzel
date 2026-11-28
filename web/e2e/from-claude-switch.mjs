// Settings → From Claude (l7mb): the switch of a found MCP server, clicked in a real browser against a mounted
// server. Off writes the state file, Rescan keeps it off, on brings the notice back, Got it closes the notice for
// good (also after a reload). argv: url engine viewport switch-file screenshot-dir.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";

const url = new URL(process.argv[2]);
url.pathname = "/doctor";
url.search = "?settings=from-claude";
const [, , , engine, viewport, stateFile, shots] = process.argv;
const size = viewport === "phone" ? { width: 390, height: 844 } : { width: 1280, height: 900 };
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const context = await browser.newContext({ serviceWorkers: "block", viewport: size });
const page = await context.newPage();
const SERVER = "notes-demo";

async function state() {
  try {
    return JSON.parse(await readFile(stateFile, "utf8"));
  } catch {
    return { disabled: [], acknowledged: [] };
  }
}

/** Wait until the server's state file says `check`; the UI shows what the server answered, the file what it kept. */
async function until(check, what) {
  for (let tries = 0; tries < 100; tries += 1) {
    if (check(await state())) return;
    await page.waitForTimeout(100);
  }
  assert.fail(`The state file never showed ${what}`);
}

const off = (saved) => saved.disabled.some((entry) => entry.name === SERVER);
// Screenshots after CSS transitions settle, so a switch is drawn in the state it reports.
async function shot(name) {
  await page.evaluate(() =>
    Promise.all(
      document
        .getAnimations()
        .filter((animation) => Number.isFinite(animation.effect?.getComputedTiming().endTime))
        .map((animation) => animation.finished.catch(() => undefined)),
    ),
  );
  await page.screenshot({ path: join(shots, `from-claude-${engine}-${viewport}-${name}.png`) });
}

async function open() {
  await page.locator("#splash").waitFor({ state: "hidden", timeout: 30000 });
  const settings = page.getByRole("dialog", { name: "Settings" });
  await settings.getByRole("heading", { name: "From Claude" }).waitFor({ timeout: 15000 });
  await settings.getByText(SERVER, { exact: true }).waitFor({ timeout: 15000 });
  return settings;
}

try {
  await page.goto(url.href);
  let settings = await open();
  const toggle = () => settings.getByRole("switch", { name: SERVER });
  assert.equal(await toggle().getAttribute("aria-checked"), "true");
  await shot("on");

  await toggle().click();
  await settings.locator(`[role="switch"][aria-checked="false"]`).waitFor();
  await until(off, `${SERVER} switched off`);
  await shot("off");

  await settings.getByRole("button", { name: /^Rescan/ }).click();
  await settings
    .getByRole("button", { name: /^Rescan/ })
    .and(page.locator(":not([aria-busy='true'])"))
    .waitFor();
  assert.equal(await toggle().getAttribute("aria-checked"), "false");
  assert.equal(off(await state()), true);

  await toggle().click();
  await settings.locator(`[role="switch"][aria-checked="true"]`).waitFor();
  await until((saved) => !off(saved), `${SERVER} switched on`);
  const notice = settings.getByRole("region", { name: "Servers switched on" });
  await notice.waitFor();
  await shot("notice");

  await notice.getByRole("button", { name: "Got it" }).click();
  await notice.waitFor({ state: "detached" });
  await until((saved) => saved.acknowledged.length > 0, "the notice closed");

  await page.reload();
  settings = await open();
  assert.equal(await toggle().getAttribute("aria-checked"), "true");
  assert.equal(await settings.getByRole("region", { name: "Servers switched on" }).count(), 0);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
  await shot("after-reload");
  const saved = await state();
  console.log(JSON.stringify({ off: off(saved), acknowledged: saved.acknowledged.length }));
} finally {
  await browser.close();
}
