import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { chromium } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";

// An expired Google sign-in at iPad portrait and phone width: the panel says it once, with one command, and the
// footer's calendar pane never floats over the panel's bottom bar (its Notification settings button).
const RAW =
  "gws is not signed in to Google, or its sign-in expired (invalid_grant: Token has been expired or revoked.). Sign in again: hz setup google.";
const [address, shots] = process.argv.slice(2);
const url = new URL(address);
await mkdir(shots, { recursive: true });
const overlap = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
const browser = await chromium.launch({ headless: true });
try {
  for (const { label, viewport } of [
    { label: "ipad", viewport: { width: 1306, height: 1740 } },
    { label: "ipad-tabs", viewport: { width: 756, height: 1100 } },
    { label: "phone", viewport: { width: 390, height: 844 } },
  ]) {
    for (const scheme of ["dark", "light"]) {
      const context = await browser.newContext({ viewport, colorScheme: scheme, serviceWorkers: "block" });
      const page = await context.newPage();
      await page.route("**/api/org/agenda", (route) =>
        route.fulfill({ json: { current: null, next: null, problem: RAW, timezone: "UTC" } }),
      );
      await page.route(
        (candidate) => candidate.pathname === "/api/org/calendar",
        (route) =>
          route.fulfill({
            json: {
              events: [],
              problem: RAW,
              fix: null,
              timezone: "UTC",
              since: new Date().toISOString(),
              until: new Date().toISOString(),
            },
          }),
      );
      await page.route("**/api/org/calendar-reminders-status", (route) =>
        route.fulfill({ json: { enabled: false, service: "not installed" } }),
      );
      await openAppWithSetupClosed(page, url);
      const footer = page.getByRole("button", { name: /^Calendar/ }).last();
      await footer.waitFor({ state: "visible" });
      await page
        .locator("header")
        .getByRole("button", { name: /calendar/i })
        .first()
        .click();
      const panel = page.getByRole("region", { name: "Calendar", exact: true });
      await panel.waitFor({ state: "visible" });
      // One message, one command, the raw error once; no second "unavailable" state.
      await panel.getByText(/sign-in expired\. On the computer that runs Heinzel, run:/).waitFor();
      assert.equal(await panel.getByText("hz setup google", { exact: true }).count(), 1);
      assert.equal(await panel.getByText("Calendar choices unavailable.").count(), 0);
      assert.equal(await panel.getByText(/reminders are off/i).count(), 0);
      await footer.hover();
      await footer.click();
      await page.waitForTimeout(500);
      await page.screenshot({ path: join(shots, `${label}-${scheme}.png`) });
      const pane = page.getByRole("region", { name: "Calendar summary", exact: true });
      const bar = await panel.getByRole("button").evaluateAll((nodes) =>
        nodes.map((node) => {
          const { x, y, width, height } = node.getBoundingClientRect();
          return { name: node.textContent, x, y, width, height };
        }),
      );
      assert.ok(bar.length > 0, "the panel has buttons to protect");
      if (await pane.count()) {
        const box = await pane.boundingBox();
        for (const button of bar) assert.ok(!overlap(box, button), `the pane covers "${button.name}"`);
      }
      assert.equal(await pane.count(), 0, "the panel is open, so the footer pane stays away");
      await context.close();
    }
  }
} finally {
  await browser.close();
}
