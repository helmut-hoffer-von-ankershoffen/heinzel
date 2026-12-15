// The Updates pane on fixed facts (e2e/update-panel.html), one state per run of the loop: the pane says ONE headline,
// names what the button installs before the click, and never names a release a newer one replaced (bead c6dbr).
// States A, B and C are the three an owner's Mac showed. Nothing is installed; the fixture answers every call.
// Arguments: [directory for screenshots] [file prefix, default "new"] [--shots-only: no assertions, for another tree]
// [--only=A,B,C: just these states].
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const args = process.argv.slice(2).filter((arg) => !arg.startsWith("--"));
const shotsOnly = process.argv.includes("--shots-only");
const [shots, prefix = "new"] = args;
const only = process.argv
  .find((arg) => arg.startsWith("--only="))
  ?.slice(7)
  .split(",");
if (shots) mkdirSync(shots, { recursive: true });

// state, query, headline, button, button enabled, texts the pane shows, texts it must not show
const STATES = [
  [
    "A",
    "state=A",
    "You have 0.9.92 · 0.9.94 is on its way",
    "Update to 0.9.94…",
    true,
    [
      "0.9.94 waits for its safety checks",
      "Last checked 06:55 · Heinzelmännchen and plugins",
      "Installs Heinzelmännchen 0.9.94 and heinzel-sm 0.4.5, then restarts.",
      "0.9.94 is not safety-checked yet. You confirm before it installs.",
    ],
    ["0.9.93", "up to date", "Updates available", "by hand"],
  ],
  [
    "B",
    "state=B&details=1",
    "You have 0.9.92 · 0.9.94 is on its way",
    "Update",
    false,
    [
      "Installed: Heinzelmännchen 0.9.92",
      "Newest release: 0.9.94 · in its safety checks",
      "Reading what would be installed (up to 30 s)…",
    ],
    ["0.9.93", "Updates Heinzelmännchen and every plugin"],
  ],
  [
    "C",
    "state=C&details=1",
    "You have 0.9.92 · 0.9.94 is on its way",
    "Update to 0.9.94…",
    true,
    [
      "Heinzelmännchen 0.9.92 → 0.9.94",
      "heinzel-sm 0.4.4 → 0.4.5",
      "9 plugins already newest",
      "3 move from git to their release: heinzel-google, heinzel-example, heinzel-weather. Same version; their settings stay.",
    ],
    ["0.9.93", "Installed from git; moves to release", "Updates Heinzelmännchen and every plugin"],
  ],
  [
    "C-newest",
    "state=C&details=1&newest=1",
    "You have 0.9.92 · 0.9.94 is on its way",
    "Update to 0.9.94…",
    true,
    ["heinzel-clock 0.9.17", "heinzel-hm 0.3.45"],
    ["Installed from git; moves to release"],
  ],
  [
    "unread",
    "state=unread&details=1",
    "You have 0.9.92 · 0.9.94 is on its way",
    "Update",
    false,
    ["The update plan couldn't be read, so nothing was changed.", "Couldn't read what would be installed."],
    [],
  ],
  [
    "ready",
    "state=ready",
    "0.9.94 and 1 plugin update install at 07:45",
    "Update to 0.9.94",
    true,
    ["Nothing to do: it installs by itself.", "Installs Heinzelmännchen 0.9.94 and heinzel-sm 0.4.5, then restarts."],
    ["not safety-checked"],
  ],
  [
    "ready-later",
    "state=ready-later",
    "Update ready: 0.9.94 installs after 09:30",
    "Update to 0.9.94",
    true,
    ["Nothing to do: it installs by itself."],
    ["not safety-checked"],
  ],
  [
    "current",
    "state=current",
    "Everything is up to date · 0.9.92",
    "Nothing to install",
    false,
    ["Nothing to install: everything is already newest."],
    ["0.9.94"],
  ],
  [
    "manual",
    "state=manual",
    "0.9.94 is available · automatic updates are off",
    "Update to 0.9.94",
    true,
    ["Nothing installs by itself: you update here."],
    [],
  ],
  [
    "auto-failed",
    "state=auto-failed",
    "Automatic update failed · 06:40",
    "Update to 0.9.94",
    true,
    ["The new version did not start, so the old one was put back.", "It tries again by itself after 12:40."],
    [],
  ],
  // The click on a release that is not safety-checked: nothing installs before the confirmation naming it.
  [
    "A-confirm",
    "state=A",
    "You have 0.9.92 · 0.9.94 is on its way",
    "Update to 0.9.94…",
    true,
    [],
    [],
    {
      confirm: "Install 0.9.94 anyway",
      says: [
        "Heinzelmännchen 0.9.94 is not safety-checked yet.",
        "It installs by itself once it has passed its checks.",
        "Installs Heinzelmännchen 0.9.94 and heinzel-sm 0.4.5, then restarts.",
      ],
    },
  ],
  [
    "unknown",
    "state=unknown",
    "Couldn't check for updates right now",
    "Update",
    false,
    ["GitHub could not be reached."],
    [],
  ],
];
const VIEWPORTS = [
  ["phone", { width: 375, height: 812 }, true],
  ["desktop", { width: 1280, height: 800 }, false],
  // A phone tall enough to show a long pane whole, for comparing screenshots (`--tall`).
  ...(process.argv.includes("--tall") ? [["phone-tall", { width: 375, height: 1640 }, true]] : []),
];

const server = await journeyServer("update-panel");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const browser = await chromium.launch();
const seen = [];
try {
  for (const [size, viewport, mobile] of VIEWPORTS) {
    for (const [name, query, headline, action, enabled, shown, hidden, click] of STATES) {
      if (only && !only.includes(name)) continue;
      const page = await browser.newPage({ viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 2 });
      const errors = [];
      page.on("pageerror", (error) => errors.push(String(error)));
      await page.goto(`http://127.0.0.1:${address.port}/e2e/update-panel.html?${query}&open=1`);
      const pane = page.locator("[data-footer-pane]");
      await pane.waitFor();
      if (!shotsOnly) {
        await page.getByRole("region", { name: headline, exact: true }).waitFor();
        const button = pane.getByRole("button", { name: action, exact: true });
        await button.waitFor();
        assert.equal(await button.isEnabled(), enabled, `${name}: "${action}" enabled`);
        for (const text of shown) await pane.getByText(text).first().waitFor();
        const words = (await pane.textContent()) ?? "";
        for (const text of hidden) assert(!words.includes(text), `${name} (${size}) must not say "${text}"`);
        // The pane never grows wider than the screen.
        const box = await pane.boundingBox();
        assert(box && box.x >= 0 && box.x + box.width <= viewport.width, `${name} (${size}) fits the width`);
      } else await page.waitForTimeout(1500);
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      let dialog = false;
      if (click && !shotsOnly) {
        await pane.getByRole("button", { name: action, exact: true }).click();
        const asked = page.getByRole("dialog");
        await asked.getByRole("button", { name: click.confirm, exact: true }).waitFor();
        for (const text of click.says) await asked.getByText(text).first().waitFor();
        dialog = true;
      }
      assert.deepEqual(errors, [], `${name} (${size}) page errors`);
      if (shots) {
        const box = await pane.boundingBox();
        const clip =
          mobile || dialog
            ? undefined
            : {
                x: Math.max(0, box.x - 260),
                y: Math.max(0, box.y - 24),
                width: viewport.width - Math.max(0, box.x - 260),
                height: viewport.height - Math.max(0, box.y - 24),
              };
        await page.screenshot({ path: join(shots, `${prefix}-${name}-${size}.png`), clip });
      }
      seen.push(`${name}/${size}`);
      await page.close();
    }
  }
} finally {
  await browser.close();
  await server.close();
}
console.log(JSON.stringify({ ok: true, states: seen.length, shotsOnly }));
