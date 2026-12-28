// Delete a Heinzel for good (ADR 0148): from its chat's own menu on a phone and from its page on a desktop, in the
// engine the driver names. One question, one press.
import assert from "node:assert/strict";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";

const [supplied, engine, phoneName, phoneId, desktopName, desktopId, shots] = process.argv.slice(2);
if (!supplied || !desktopId || !shots)
  throw new Error("Usage: heinzel-delete.mjs URL ENGINE PHONE ID DESKTOP ID SHOTS");
const token = new URL(supplied).hash.match(/(?:^#|&)token=([^&]+)/)?.[1] ?? "";
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });

/** One damaged chat is there that nobody can tell: it is named, and goes only by its own press. */
async function damagedChat(page, name, layout, press) {
  const after = page.getByRole("alertdialog", { name: `${name} is deleted` });
  await after.getByText(`One damaged chat may still hold words of ${name}.`).waitFor({ timeout: 10000 });
  const too = after.getByRole("button", { name: "Delete that chat, too" });
  const box = await too.boundingBox();
  assert.ok(box && box.x >= 0 && box.x + box.width <= layout.viewport.width && box.height >= 44, "the press fits");
  await page.screenshot({ path: join(shots, `delete-damaged-${engine}-${name}.png`) });
  if (press) {
    await too.click();
    await after.getByText("That chat is deleted.").waitFor({ timeout: 10000 });
    await page.screenshot({ path: join(shots, `delete-damaged-gone-${engine}-${name}.png`) });
  }
  await after.getByRole("button", { name: "Close" }).click();
}

async function deleteOne(name, sessionId, from, layout, press) {
  const context = await browser.newContext({ serviceWorkers: "block", ...layout });
  const page = await context.newPage();
  try {
    const target = new URL(supplied);
    if (from === "page") target.pathname = `/heinzel/${sessionId}`;
    else target.search = `?chat=${sessionId}`;
    await page.goto(target.href);
    await page.locator("#splash").waitFor({ state: "hidden", timeout: 30000 });
    const setup = page.getByRole("dialog");
    await setup.waitFor({ state: "visible", timeout: 5000 }).catch(() => {});
    if (await setup.isVisible().catch(() => false)) await setup.getByRole("button", { name: "Close setup" }).click();
    if (from === "page") {
      const pageTab = page.getByRole("tab", { name: "Page", exact: true });
      if (await pageTab.isVisible().catch(() => false)) await pageTab.click();
    } else {
      const head = page.getByRole("button", { name: new RegExp(`^${name}.*Switch Heinzel$`) });
      await head.waitFor({ timeout: 30000 });
      await head.click();
    }
    const remove = page.getByRole("button", { name: `Delete ${name} for good…` });
    await remove.waitFor({ timeout: 30000 });
    await remove.scrollIntoViewIfNeeded();
    await page.screenshot({ path: join(shots, `delete-menu-${engine}-${name}.png`) });
    const width = layout.viewport.width;
    const at = await remove.boundingBox();
    assert.ok(at && at.x >= 0 && at.x + at.width <= width, "Delete fits the screen");
    await remove.click();
    const dialog = page.getByRole("alertdialog", { name: `Delete ${name} for good?` });
    await dialog.waitFor({ timeout: 10000 });
    await dialog.getByText("There is no way back.").waitFor();
    const go = dialog.getByRole("button", { name: "Delete for good" });
    await page.waitForFunction((button) => !button.disabled, await go.elementHandle());
    const box = await go.boundingBox();
    assert.ok(box && box.x >= 0 && box.x + box.width <= width && box.y + box.height <= layout.viewport.height);
    assert.equal(
      await dialog.getByRole("button", { name: `Keep ${name}` }).evaluate((b) => b === document.activeElement),
      true,
    );
    await page.screenshot({ path: join(shots, `delete-question-${engine}-${name}.png`) });
    const deleted = page.waitForResponse(
      (response) => new URL(response.url()).pathname === "/api/heinzel/delete-for-good",
    );
    await go.click();
    assert.equal((await deleted).status(), 200);
    await dialog.waitFor({ state: "hidden", timeout: 10000 });
    await damagedChat(page, name, layout, press);
    await page.waitForURL((url) => !url.href.includes(sessionId), { timeout: 10000 });
    await page.screenshot({ path: join(shots, `delete-after-${engine}-${name}.png`) });
  } finally {
    await context.close();
  }
}

try {
  const phone = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };
  await deleteOne(phoneName, phoneId, "chat", phone, false);
  await deleteOne(
    desktopName,
    desktopId,
    "page",
    { viewport: { width: 1280, height: 900 }, colorScheme: "dark" },
    true,
  );
  console.log(JSON.stringify({ completed: true }));
} catch (error) {
  process.stderr.write(`${String(error).replaceAll(decodeURIComponent(token), "<redacted-session>")}\n`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
